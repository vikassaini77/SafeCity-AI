"""Security helpers: credential encryption, stream URL masking, SSRF validation, and upload sanitization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import os
import socket
import time
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, urlunparse

from cryptography.fernet import Fernet, InvalidToken

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _get_fernet() -> Fernet:
    explicit_key = os.getenv("CAMERA_ENCRYPTION_KEY", "").strip()
    if explicit_key:
        try:
            return Fernet(explicit_key.encode("utf-8"))
        except Exception:
            digest = hashlib.sha256(explicit_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    fallback_seed = os.getenv("JWT_SECRET", "safecity-dev-camera-key-change-me")
    digest = hashlib.sha256(fallback_seed.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: Optional[str]) -> Optional[str]:
    if not plaintext:
        return None
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: Optional[str]) -> Optional[str]:
    if not ciphertext:
        return None
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def mask_stream_url(url: str) -> str:
    """Mask embedded credentials in RTSP/HTTP URLs before returning to clients."""
    if not url:
        return ""
    parsed = urlparse(url)
    if not parsed.scheme:
        return url
    if parsed.username or parsed.password:
        host = parsed.hostname or ""
        port_part = f":{parsed.port}" if parsed.port else ""
        netloc = f"***:***@{host}{port_part}"
        return urlunparse(parsed._replace(netloc=netloc))
    return url


def _is_blocked_ip(ip_str: str, allow_private_lan: bool, allow_localhost: bool) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return True
    if ip_obj.is_loopback and not allow_localhost:
        return True
    if ip_obj.is_private and not allow_private_lan:
        return True
    return False


def validate_camera_source(
    source_type: str,
    stream_url: str,
    *,
    allow_private_lan: bool = True,
    allow_localhost: Optional[bool] = None,
) -> str:
    """
    Validate camera source URLs against SSRF and unsafe schemes.

    Blocks file://, metadata IPs (169.254.169.254), and loopback unless explicitly allowed.
    """
    src = (source_type or "").strip().lower()
    raw = (stream_url or "").strip()
    if not raw:
        raise ValueError("stream_url cannot be empty.")

    if allow_localhost is None:
        allow_localhost = os.getenv("ALLOW_LOCALHOST_CAMERAS", "false").lower() in {"1", "true", "yes"}

    if src == "usb":
        if not raw.isdigit() or not (0 <= int(raw) <= 16):
            raise ValueError("USB camera source must be a device index between 0 and 16.")
        return raw

    if src == "demo":
        if raw.startswith("/safecity_demo") or raw.startswith("demo://"):
            return raw
        raise ValueError("Demo source must reference an authorized /safecity_demo* or demo:// asset.")

    if src == "upload":
        resolved = validate_safe_media_path(raw, allowed_roots=("uploads", "sample_videos"))
        return str(resolved)

    if src not in {"rtsp", "onvif", "ip_camera", "nvr"}:
        raise ValueError(f"Unsupported camera source_type: {source_type}")

    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"rtsp", "rtsps", "http", "https"}:
        raise ValueError(f"Blocked camera URL scheme '{parsed.scheme}'. Allowed: rtsp, rtsps, http, https.")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Camera URL must include a valid hostname or IP address.")

    if host in {"localhost", "localhost.localdomain"} and not allow_localhost:
        raise ValueError("Loopback camera hostnames are blocked by SSRF policy.")

    if _is_blocked_ip(host, allow_private_lan=allow_private_lan, allow_localhost=allow_localhost):
        raise ValueError(f"Camera IP '{host}' is blocked by SSRF policy.")

    # Resolve DNS hostname if it isn't already a literal IP
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 554, type=socket.SOCK_STREAM)
            for info in infos:
                resolved_ip = info[4][0]
                if _is_blocked_ip(resolved_ip, allow_private_lan=allow_private_lan, allow_localhost=allow_localhost):
                    raise ValueError(f"Camera host '{host}' resolved to blocked IP '{resolved_ip}'.")
        except socket.gaierror:
            # Offline/unresolvable host will fail cleanly during connection test
            pass

    return raw


def validate_safe_media_path(raw_path: str, allowed_roots: tuple[str, ...] = ("uploads", "sample_videos")) -> Path:
    """Prevent arbitrary filesystem reads by restricting local media paths to allowed subdirectories."""
    candidate = Path(raw_path).resolve()
    for root in allowed_roots:
        root_path = Path(root).resolve()
        try:
            candidate.relative_to(root_path)
            return candidate
        except ValueError:
            continue
    raise ValueError(f"Media path outside allowed directories ({', '.join(allowed_roots)}).")


def sanitize_video_upload(filename: Optional[str], upload_dir: str = "uploads") -> Path:
    """Validate uploaded video extension and return a UUID-safe path inside upload_dir."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ValueError(
            f"Unsupported video format '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}."
        )
    target_dir = Path(upload_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / f"{uuid.uuid4().hex}{ext}"


def _media_hmac_secret() -> bytes:
    secret = os.getenv("MEDIA_SIGNING_SECRET") or os.getenv("JWT_SECRET") or "safecity-media-dev-secret"
    return secret.encode("utf-8")


def sign_media_path(rel_path: str, organization_id: str, ttl_seconds: int = 300) -> str:
    """Create a short-lived HMAC-signed query string for authenticated media access."""
    clean = rel_path.lstrip("/\\")
    exp = int(time.time()) + ttl_seconds
    payload = f"{organization_id}:{clean}:{exp}".encode("utf-8")
    sig = hmac.new(_media_hmac_secret(), payload, hashlib.sha256).hexdigest()
    return f"/api/media/{clean}?org={organization_id}&exp={exp}&sig={sig}"


def verify_media_signature(rel_path: str, organization_id: str, exp: int, sig: str) -> bool:
    if exp < int(time.time()):
        return False
    clean = rel_path.lstrip("/\\")
    payload = f"{organization_id}:{clean}:{exp}".encode("utf-8")
    expected = hmac.new(_media_hmac_secret(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)
