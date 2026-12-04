"""Enterprise authentication, JWT access/refresh rotation, API keys, brute-force protection, and RBAC."""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Iterable, Optional, Set, Tuple

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel
from sqlalchemy.orm import Session

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

ALL_ROLES = {
    "platform_super_admin",
    "org_owner",
    "org_admin",
    "safety_manager",
    "security_operator",
    "analyst",
    "viewer",
}

ROLE_ALIASES = {
    "admin": "org_admin",
    "operator": "security_operator",
    "owner": "org_owner",
}

_DEV_EPHEMERAL_SECRET = secrets.token_urlsafe(32)


def get_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    env_name = os.getenv("APP_ENV", os.getenv("ENV", "development")).strip().lower()
    if secret and secret != "super-secret-safecity-key" and len(secret) >= 16:
        return secret
    if env_name == "production":
        raise RuntimeError("JWT_SECRET must be set (>= 16 chars) in production.")
    return secret or _DEV_EPHEMERAL_SECRET


def normalize_role(role: str) -> str:
    r = (role or "security_operator").strip().lower()
    r = ROLE_ALIASES.get(r, r)
    return r if r in ALL_ROLES else "viewer"


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, get_jwt_secret(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[ALGORITHM])
        if payload.get("type") not in (None, "access"):
            return None
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def generate_api_key() -> Tuple[str, str, str]:
    """Return (raw_key, key_prefix, sha256_hash)."""
    raw = f"sc_live_{secrets.token_urlsafe(32)}"
    return raw, raw[:14], hash_token(raw)


class LoginRateLimiter:
    """Sliding-window brute-force protection for authentication endpoints."""

    def __init__(self, max_attempts: int = 5, window_seconds: float = 300.0) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> Deque[float]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        dq = self._failures[key]
        while dq and dq[0] < cutoff:
            dq.popleft()
        return dq

    def check_allowed(self, key: str) -> None:
        dq = self._prune(key)
        if len(dq) >= self.max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed authentication attempts. Try again later.",
            )

    def record_failure(self, key: str) -> None:
        dq = self._prune(key)
        dq.append(time.monotonic())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


login_rate_limiter = LoginRateLimiter()

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


class AuthContext(BaseModel):
    user_id: int
    email: str
    name: str
    organization_id: str
    role: str
    is_platform_admin: bool = False
    auth_method: str = "jwt"


def get_auth_context(
    token: Optional[str] = Depends(oauth2_scheme),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    x_org_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
) -> AuthContext:
    """
    Authenticate caller via JWT Bearer or X-API-Key and resolve strict tenant/RBAC context.
    """
    from app.utils.database import (
        ApiKeyDB,
        OrgMembershipDB,
        SessionLocal,
        UserDB,
        _utcnow_iso,
    )

    db: Session = SessionLocal()
    try:
        if x_api_key:
            key_row = (
                db.query(ApiKeyDB)
                .filter(ApiKeyDB.key_hash == hash_token(x_api_key), ApiKeyDB.revoked_at.is_(None))
                .first()
            )
            if not key_row:
                raise HTTPException(status_code=401, detail="Invalid or revoked API key.")
            key_row.last_used_at = _utcnow_iso()
            db.commit()
            return AuthContext(
                user_id=key_row.created_by or 0,
                email=f"apikey:{key_row.key_prefix}@safecity.local",
                name=key_row.name,
                organization_id=key_row.organization_id,
                role="security_operator",
                is_platform_admin=False,
                auth_method="api_key",
            )

        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication credentials required.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        payload = decode_access_token(token)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        email = payload.get("sub")
        user = db.query(UserDB).filter(UserDB.email == email).first() if email else None
        if not user:
            raise HTTPException(status_code=401, detail="User account not found.")

        is_super = bool(getattr(user, "is_platform_admin", False))
        requested_org = x_org_id or payload.get("org_id") or None

        if requested_org:
            membership = (
                db.query(OrgMembershipDB)
                .filter(
                    OrgMembershipDB.user_id == user.id,
                    OrgMembershipDB.organization_id == requested_org,
                    OrgMembershipDB.status == "active",
                )
                .first()
            )
            if not membership and not is_super:
                try:
                    from app.utils.database import record_security_event_db

                    record_security_event_db(
                        organization_id=requested_org,
                        event_type="cross_tenant_blocked",
                        severity="high",
                        actor_email=user.email,
                        resource="auth.org_scope",
                        blocked=True,
                        details={"attempted_org": requested_org},
                    )
                except Exception:
                    pass
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied to the requested organization.",
                )
            org_id = requested_org
            role = "platform_super_admin" if is_super else normalize_role(membership.role)
        else:
            membership = (
                db.query(OrgMembershipDB)
                .filter(OrgMembershipDB.user_id == user.id, OrgMembershipDB.status == "active")
                .order_by(OrgMembershipDB.id.asc())
                .first()
            )
            org_id = membership.organization_id if membership else ""
            role = (
                "platform_super_admin"
                if is_super
                else normalize_role(membership.role if membership else user.role)
            )

        return AuthContext(
            user_id=user.id,
            email=user.email,
            name=user.name,
            organization_id=org_id,
            role=role,
            is_platform_admin=is_super,
            auth_method="jwt",
        )
    finally:
        db.close()


def require_roles(*allowed_roles: str):
    """FastAPI dependency enforcing backend RBAC."""
    allowed_set: Set[str] = {normalize_role(r) for r in allowed_roles}

    def _checker(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        if ctx.is_platform_admin or ctx.role == "platform_super_admin":
            return ctx
        if ctx.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{ctx.role}' lacks permission for this operation.",
            )
        return ctx

    return _checker
