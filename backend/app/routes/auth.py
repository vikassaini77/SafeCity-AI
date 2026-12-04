"""Enterprise authentication routes: registration, email verification, refresh rotation, logout, and profile."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.utils.auth import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    REFRESH_TOKEN_EXPIRE_DAYS,
    AuthContext,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    get_auth_context,
    get_password_hash,
    hash_token,
    login_rate_limiter,
    normalize_role,
    verify_password,
)
from app.utils.database import (
    AuditLogDB,
    OrganizationDB,
    OrgMembershipDB,
    SessionDB,
    SiteDB,
    UserDB,
    _utcnow_iso,
    get_db,
    record_security_event_db,
)
from app.utils.security import ALLOWED_IMAGE_EXTENSIONS, decrypt_secret, encrypt_secret

router = APIRouter()

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
MAX_AVATAR_BYTES = 2 * 1024 * 1024


class UserCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    organization_name: Optional[str] = Field(default=None, max_length=150)
    industry: str = Field(default="manufacturing", max_length=80)


class UserLogin(BaseModel):
    email: str
    password: str
    totp_code: Optional[str] = Field(default=None, max_length=12)


class MFAVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


def _generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _verify_totp_code(secret_b32: str, code: str, window: int = 1) -> bool:
    clean_code = re.sub(r"\s+", "", code or "")
    if not clean_code.isdigit() or len(clean_code) != 6:
        return False
    padded = secret_b32.upper() + "=" * ((8 - len(secret_b32) % 8) % 8)
    try:
        key = base64.b32decode(padded, casefold=True)
    except Exception:
        return False
    counter = int(time.time() // 30)
    for offset in range(-window, window + 1):
        msg = struct.pack(">Q", counter + offset)
        digest = hmac.new(key, msg, hashlib.sha1).digest()
        pos = digest[-1] & 0x0F
        truncated = struct.unpack(">I", digest[pos : pos + 4])[0] & 0x7FFFFFFF
        if f"{truncated % 1_000_000:06d}" == clean_code:
            return True
    return False


class RefreshRequest(BaseModel):
    refresh_token: str


class VerifyEmailRequest(BaseModel):
    token: str


class UserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    department: Optional[str] = None
    organization: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    employee_id: Optional[str] = None


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "org"
    return f"{slug[:32]}-{secrets.token_hex(3)}"


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    email = payload.get("sub")
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.query(UserDB).filter(UserDB.email == email).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _create_user_org_and_site(db: Session, user: UserDB, org_name: str, industry: str) -> OrganizationDB:
    org_id = f"org-{uuid.uuid4().hex[:10]}"
    org = OrganizationDB(
        id=org_id,
        name=org_name,
        slug=_slugify(org_name),
        industry=industry,
        plan_tier="starter",
        camera_quota=4,
        retention_days=7,
        status="active",
        created_at=_utcnow_iso(),
    )
    db.add(org)
    db.add(
        SiteDB(
            id=f"site-{uuid.uuid4().hex[:8]}",
            organization_id=org_id,
            name="Primary Facility",
            address="",
            timezone="UTC",
            shift_config_json="{}",
            created_at=_utcnow_iso(),
        )
    )
    db.add(
        OrgMembershipDB(
            organization_id=org_id,
            user_id=user.id,
            role="org_owner",
            site_scope_json="[]",
            status="active",
            created_at=_utcnow_iso(),
        )
    )
    user.organization = org_name
    user.role = "org_owner"
    return org


def _issue_session_tokens(db: Session, user: UserDB, org_id: str, role: str, request: Optional[Request]) -> dict:
    access_token = create_access_token(
        data={"sub": user.email, "org_id": org_id, "role": role},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    raw_refresh = generate_refresh_token()
    expires_at = (datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)).isoformat()
    ip_addr = request.client.host if (request and request.client) else ""
    ua = (request.headers.get("user-agent", "")[:250]) if request else ""
    db.add(
        SessionDB(
            id=f"sess-{uuid.uuid4().hex[:12]}",
            user_id=user.id,
            organization_id=org_id,
            refresh_token_hash=hash_token(raw_refresh),
            revoked=False,
            expires_at=expires_at,
            ip_address=ip_addr,
            user_agent=ua,
            created_at=_utcnow_iso(),
        )
    )
    return {"access_token": access_token, "refresh_token": raw_refresh, "token_type": "bearer"}


@router.post("/register")
def register(user: UserCreate, db: Session = Depends(get_db)):
    email_norm = user.email.strip().lower()
    if db.query(UserDB).filter(UserDB.email == email_norm).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    hashed_pw = get_password_hash(user.password)
    verify_token = secrets.token_urlsafe(24)

    try:
        new_user = UserDB(
            email=email_norm,
            hashed_password=hashed_pw,
            name=user.name.strip(),
            role="org_owner" if user.organization_name else "security_operator",
            is_verified=False,
            verification_token=verify_token,
        )
        db.add(new_user)
        db.flush()

        org_id = None
        if user.organization_name:
            org = _create_user_org_and_site(db, new_user, user.organization_name.strip(), user.industry)
            org_id = org.id

        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")

    return {
        "message": "User registered successfully. Please verify your email.",
        "organization_id": org_id,
        "verification_required": True,
        "dev_verification_token": verify_token if os.getenv("APP_ENV", "development") != "production" else None,
    }


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    user = db.query(UserDB).filter(UserDB.verification_token == payload.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid verification token.")
    user.is_verified = True
    user.verification_token = None
    db.commit()
    return {"verified": True, "email": user.email}


@router.post("/login")
def login(user: UserLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    email_norm = user.email.strip().lower()
    ip_addr = request.client.host if request.client else "unknown"
    rate_key = f"{ip_addr}:{email_norm}"
    login_rate_limiter.check_allowed(rate_key)

    db_user = db.query(UserDB).filter(UserDB.email == email_norm).first()
    if not db_user or not verify_password(user.password, db_user.hashed_password):
        login_rate_limiter.record_failure(rate_key)
        record_security_event_db(
            organization_id="org-none",
            event_type="login_failed",
            severity="medium",
            actor_email=email_norm,
            source_ip=ip_addr,
            resource="/api/auth/login",
            blocked=True,
            details={"reason": "invalid_credentials"},
        )
        raise HTTPException(status_code=400, detail="Incorrect email or password")

    if bool(getattr(db_user, "mfa_enabled", False)):
        raw_secret = decrypt_secret(getattr(db_user, "mfa_secret_enc", None))
        if not user.totp_code or not raw_secret or not _verify_totp_code(raw_secret, user.totp_code):
            login_rate_limiter.record_failure(rate_key)
            record_security_event_db(
                organization_id="org-none",
                event_type="login_failed",
                severity="high",
                actor_email=email_norm,
                source_ip=ip_addr,
                resource="/api/auth/login",
                blocked=True,
                details={"reason": "mfa_required_or_invalid"},
            )
            raise HTTPException(status_code=401, detail="MFA verification code required or invalid.")

    login_rate_limiter.reset(rate_key)

    memberships = (
        db.query(OrgMembershipDB)
        .filter(OrgMembershipDB.user_id == db_user.id, OrgMembershipDB.status == "active")
        .order_by(OrgMembershipDB.id.asc())
        .all()
    )
    if memberships:
        active_org_id = memberships[0].organization_id
        active_role = normalize_role(memberships[0].role)
    else:
        active_org_id = ""
        active_role = normalize_role(db_user.role)

    tokens = _issue_session_tokens(db, db_user, active_org_id, active_role, request)
    db.add(
        AuditLogDB(
            organization_id=active_org_id or "org-none",
            actor_user_id=db_user.id,
            action="auth.login",
            resource_type="session",
            resource_id=str(db_user.id),
            ip_address=ip_addr,
            created_at=_utcnow_iso(),
        )
    )
    db.commit()

    if os.getenv("COOKIE_AUTH_ENABLED", "false").lower() in {"1", "true", "yes"}:
        is_prod = os.getenv("APP_ENV", "development").lower() == "production"
        response.set_cookie(
            key="safecity_session",
            value=tokens["access_token"],
            httponly=True,
            secure=is_prod,
            samesite="lax",
            max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    return {
        **tokens,
        "user": {
            "id": db_user.id,
            "email": db_user.email,
            "name": db_user.name,
            "role": active_role,
            "organization_id": active_org_id,
            "is_platform_admin": bool(getattr(db_user, "is_platform_admin", False)),
            "mfa_enabled": bool(getattr(db_user, "mfa_enabled", False)),
            "department": db_user.department,
            "organization": db_user.organization,
            "phone": db_user.phone,
            "location": db_user.location,
            "employee_id": db_user.employee_id,
            "profile_picture": db_user.profile_picture,
            "is_verified": bool(db_user.is_verified),
        },
    }


@router.post("/mfa/enroll")
def enroll_mfa(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    user = db.query(UserDB).filter(UserDB.id == ctx.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    secret = _generate_totp_secret()
    user.mfa_secret_enc = encrypt_secret(secret)
    user.mfa_enabled = False
    db.commit()
    uri = f"otpauth://totp/SafeCityAI:{user.email}?secret={secret}&issuer=SafeCityAI"
    return {"secret": secret, "provisioning_uri": uri, "mfa_enabled": False}


@router.post("/mfa/verify")
def verify_and_enable_mfa(
    payload: MFAVerifyRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    user = db.query(UserDB).filter(UserDB.id == ctx.user_id).first()
    if not user or not user.mfa_secret_enc:
        raise HTTPException(status_code=400, detail="MFA enrollment has not been initiated.")
    secret = decrypt_secret(user.mfa_secret_enc)
    if not secret or not _verify_totp_code(secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid MFA verification code.")
    user.mfa_enabled = True
    db.commit()
    return {"mfa_enabled": True}


@router.post("/mfa/disable")
def disable_mfa(
    payload: MFAVerifyRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    user = db.query(UserDB).filter(UserDB.id == ctx.user_id).first()
    if not user or not user.mfa_enabled or not user.mfa_secret_enc:
        raise HTTPException(status_code=400, detail="MFA is not currently enabled.")
    secret = decrypt_secret(user.mfa_secret_enc)
    if not secret or not _verify_totp_code(secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid MFA verification code.")
    user.mfa_enabled = False
    user.mfa_secret_enc = None
    db.commit()
    return {"mfa_enabled": False}


@router.post("/refresh")
def refresh_tokens(payload: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    token_hash = hash_token(payload.refresh_token)
    sess = db.query(SessionDB).filter(SessionDB.refresh_token_hash == token_hash).first()
    if not sess:
        raise HTTPException(status_code=401, detail="Invalid refresh token.")

    if sess.revoked:
        # Refresh token reuse detected -> revoke all sessions for this user
        db.query(SessionDB).filter(SessionDB.user_id == sess.user_id).update({"revoked": True})
        db.commit()
        raise HTTPException(status_code=401, detail="Refresh token already revoked; all sessions terminated.")

    if datetime.fromisoformat(sess.expires_at) < datetime.now(timezone.utc):
        sess.revoked = True
        db.commit()
        raise HTTPException(status_code=401, detail="Refresh token expired.")

    user = db.query(UserDB).filter(UserDB.id == sess.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found.")

    membership = (
        db.query(OrgMembershipDB)
        .filter(
            OrgMembershipDB.user_id == user.id,
            OrgMembershipDB.organization_id == sess.organization_id,
            OrgMembershipDB.status == "active",
        )
        .first()
    )
    role = normalize_role(membership.role if membership else user.role)

    # Rotate: revoke used token & issue new pair
    sess.revoked = True
    new_tokens = _issue_session_tokens(db, user, sess.organization_id, role, request)
    db.commit()
    return new_tokens


@router.post("/logout")
def logout(
    payload: Optional[RefreshRequest] = None,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    if payload and payload.refresh_token:
        db.query(SessionDB).filter(
            SessionDB.user_id == ctx.user_id,
            SessionDB.refresh_token_hash == hash_token(payload.refresh_token),
        ).update({"revoked": True})
    else:
        db.query(SessionDB).filter(SessionDB.user_id == ctx.user_id).update({"revoked": True})
    db.commit()
    return {"logged_out": True}


@router.get("/me")
def read_users_me(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    current_user = db.query(UserDB).filter(UserDB.id == ctx.user_id).first()
    if not current_user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "role": ctx.role,
        "organization_id": ctx.organization_id,
        "department": current_user.department,
        "organization": current_user.organization,
        "phone": current_user.phone,
        "location": current_user.location,
        "employee_id": current_user.employee_id,
        "profile_picture": current_user.profile_picture,
        "is_verified": bool(current_user.is_verified),
    }


@router.put("/profile")
def update_profile(
    profile_update: UserUpdate,
    current_user: UserDB = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    update_data = profile_update.model_dump(exclude_unset=True)
    if not update_data:
        return {"message": "No fields to update"}
    for key, value in update_data.items():
        setattr(current_user, key, value)
    try:
        db.commit()
        db.refresh(current_user)
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update profile")
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "role": current_user.role,
        "department": current_user.department,
        "organization": current_user.organization,
        "phone": current_user.phone,
        "location": current_user.location,
        "employee_id": current_user.employee_id,
        "profile_picture": current_user.profile_picture,
    }


@router.post("/profile/picture")
async def upload_profile_picture(
    file: UploadFile = File(...),
    current_user: UserDB = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported image extension.")
    content = await file.read()
    if not content or len(content) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="Avatar image must be between 1 byte and 2 MB.")

    os.makedirs("avatars", exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = Path("avatars") / filename
    filepath.write_bytes(content)

    url = f"/avatars/{filename}"
    current_user.profile_picture = url
    db.commit()
    return {"profile_picture": url}


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8, max_length=128)


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    from app.utils.email import send_reset_email

    ip_addr = request.client.host if request.client else "unknown"
    login_rate_limiter.check_allowed(f"reset:{ip_addr}")
    login_rate_limiter.record_failure(f"reset:{ip_addr}")

    user = db.query(UserDB).filter(UserDB.email == req.email.strip().lower()).first()
    if not user:
        return {"message": "If that email exists, a reset link was sent."}

    token = secrets.token_hex(32)
    expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    user.reset_token = hash_token(token)
    user.reset_token_expiry = expiry
    db.commit()
    send_reset_email(user.email, token)
    return {"message": "If that email exists, a reset link was sent."}


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(UserDB).filter(UserDB.reset_token == hash_token(req.token)).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token.")
    if user.reset_token_expiry:
        expiry_dt = datetime.fromisoformat(user.reset_token_expiry)
        if expiry_dt.tzinfo is None:
            expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expiry_dt:
            raise HTTPException(status_code=400, detail="Reset token has expired.")

    user.hashed_password = get_password_hash(req.new_password)
    user.reset_token = None
    user.reset_token_expiry = None
    # Revoke active sessions on password reset
    db.query(SessionDB).filter(SessionDB.user_id == user.id).update({"revoked": True})
    db.commit()
    return {"message": "Password successfully reset."}
