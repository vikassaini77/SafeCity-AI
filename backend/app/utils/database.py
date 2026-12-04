"""Database models, lightweight schema migration, and persistence helpers."""

from __future__ import annotations

import datetime
import json
import os
import re
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import Boolean, Column, Float, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from app.utils.security import decrypt_secret, encrypt_secret, mask_stream_url

# Support Postgres via DATABASE_URL, fallback to SQLite
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./safecity.db")

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_size=int(os.getenv("DB_POOL_SIZE", "10")),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "20")),
        pool_recycle=int(os.getenv("DB_POOL_RECYCLE", "1800")),
    )
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class UserDB(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    name = Column(String, nullable=False)
    role = Column(String, default="security_operator", nullable=False)
    department = Column(String, default="")
    organization = Column(String, default="")
    phone = Column(String, default="")
    location = Column(String, default="")
    employee_id = Column(String, default="")
    profile_picture = Column(String, default="")
    reset_token = Column(String, nullable=True)
    reset_token_expiry = Column(String, nullable=True)
    is_verified = Column(Boolean, default=False, nullable=False)
    verification_token = Column(String, nullable=True)
    is_platform_admin = Column(Boolean, default=False, nullable=False)
    mfa_enabled = Column(Boolean, default=False, nullable=False)
    mfa_secret_enc = Column(String, nullable=True)


class OrganizationDB(Base):
    __tablename__ = "organizations"
    id = Column(String, primary_key=True, index=True)
    name = Column(String, nullable=False)
    slug = Column(String, unique=True, index=True, nullable=False)
    industry = Column(String, default="manufacturing", nullable=False)
    plan_tier = Column(String, default="starter", nullable=False)
    camera_quota = Column(Integer, default=4, nullable=False)
    retention_days = Column(Integer, default=7, nullable=False)
    status = Column(String, default="active", nullable=False)
    ai_mode = Column(String, default="privacy_redacted_cloud", nullable=False)
    ai_kill_switch = Column(Boolean, default=False, nullable=False)
    created_at = Column(String, nullable=False)


class SiteDB(Base):
    __tablename__ = "sites"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, index=True, nullable=False)
    name = Column(String, nullable=False)
    address = Column(String, default="", nullable=False)
    timezone = Column(String, default="UTC", nullable=False)
    shift_config_json = Column(Text, default="{}", nullable=False)
    created_at = Column(String, nullable=False)


class OrgMembershipDB(Base):
    __tablename__ = "org_memberships"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, index=True, nullable=False)
    user_id = Column(Integer, index=True, nullable=False)
    role = Column(String, default="security_operator", nullable=False)
    site_scope_json = Column(Text, default="[]", nullable=False)
    invited_by = Column(Integer, nullable=True)
    status = Column(String, default="active", nullable=False)
    invitation_token = Column(String, nullable=True, index=True)
    created_at = Column(String, nullable=False)


class SessionDB(Base):
    __tablename__ = "sessions"
    id = Column(String, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    organization_id = Column(String, default="org-default", nullable=False)
    refresh_token_hash = Column(String, index=True, nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    expires_at = Column(String, nullable=False)
    ip_address = Column(String, default="", nullable=False)
    user_agent = Column(String, default="", nullable=False)
    created_at = Column(String, nullable=False)


class ApiKeyDB(Base):
    __tablename__ = "api_keys"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, index=True, nullable=False)
    name = Column(String, nullable=False)
    key_prefix = Column(String, nullable=False)
    key_hash = Column(String, index=True, nullable=False)
    scopes_json = Column(Text, default="[]", nullable=False)
    created_by = Column(Integer, nullable=True)
    last_used_at = Column(String, nullable=True)
    revoked_at = Column(String, nullable=True)
    created_at = Column(String, nullable=False)


class AuditLogDB(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, index=True, nullable=False)
    actor_user_id = Column(Integer, nullable=True)
    action = Column(String, nullable=False)
    resource_type = Column(String, nullable=False)
    resource_id = Column(String, default="", nullable=False)
    metadata_json = Column(Text, default="{}", nullable=False)
    ip_address = Column(String, default="", nullable=False)
    created_at = Column(String, nullable=False)


class EventDB(Base):
    __tablename__ = "events"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True)
    site_id = Column(String, nullable=True, index=True)
    type = Column(String, nullable=False)
    timestamp = Column(String, nullable=False)
    path = Column(String, nullable=False)
    track_ids = Column(String)
    camera_id = Column(String, default="cam-main")
    site_name = Column(String, default="Main Facility")
    severity = Column(String, default="high")
    review_status = Column(String, default="pending_review")
    lifecycle_status = Column(String, default="pending_review")
    model_version = Column(String, default="yolov8n-coco-1.0")
    video_clip_path = Column(String, nullable=True)
    assigned_to = Column(String, nullable=True)
    resolution_notes = Column(Text, nullable=True)
    resolved_at = Column(String, nullable=True)
    idempotency_key = Column(String, index=True, nullable=True)


class IncidentCommentDB(Base):
    __tablename__ = "incident_comments"
    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(Integer, index=True, nullable=False)
    actor = Column(String, default="operator", nullable=False)
    action_type = Column(String, default="comment", nullable=False)
    comment = Column(Text, nullable=False)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(String, nullable=False)


class NotificationLogDB(Base):
    __tablename__ = "notification_logs"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True)
    event_id = Column(Integer, index=True, nullable=True)
    channel = Column(String, nullable=False)
    recipient = Column(String, nullable=False)
    severity = Column(String, default="medium", nullable=False)
    status = Column(String, nullable=False)
    attempts = Column(Integer, default=1, nullable=False)
    error_message = Column(Text, nullable=True)
    acknowledged = Column(Boolean, default=False, nullable=False)
    created_at = Column(String, nullable=False)


class IncidentIntelligenceDB(Base):
    __tablename__ = "incident_intelligence"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True)
    event_id = Column(Integer, index=True, nullable=True)
    camera_id = Column(String, default="cam-main", index=True)
    event_type = Column(String, nullable=False)
    status = Column(String, default="queued", nullable=False)
    review_status = Column(String, default="pending_review", nullable=False)
    reviewed_by = Column(String, nullable=True)
    review_notes = Column(Text, nullable=True)
    provider = Column(String, nullable=True)
    model = Column(String, nullable=True)
    fallback_used = Column(Boolean, default=False)
    latency_ms = Column(Float, nullable=True)
    redacted_snapshot_path = Column(String, nullable=True)
    raw_snapshot_path = Column(String, nullable=True)
    redaction_applied = Column(Boolean, default=False)
    analysis_json = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    retention_expires_at = Column(String, nullable=True)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class SafetyRuleDB(Base):
    __tablename__ = "safety_rules"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True)
    site_id = Column(String, nullable=True, index=True)
    camera_id = Column(String, index=True, nullable=False)
    site_name = Column(String, default="Main Facility", nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, default="", nullable=False)
    rule_type = Column(String, nullable=False)
    plugin_id = Column(String, nullable=False)
    geometry_json = Column(Text, nullable=False)
    classes_json = Column(Text, nullable=False)
    min_duration_seconds = Column(Float, default=1.0, nullable=False)
    confidence_threshold = Column(Float, default=0.45, nullable=False)
    cooldown_seconds = Column(Float, default=10.0, nullable=False)
    schedule_json = Column(Text, nullable=False)
    severity = Column(String, default="high", nullable=False)
    recipients_json = Column(Text, nullable=False)
    escalation_policy_json = Column(Text, nullable=False)
    calibration_json = Column(Text, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    enabled = Column(Boolean, default=True, nullable=False)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class RuleAuditLogDB(Base):
    __tablename__ = "rule_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    rule_id = Column(String, index=True, nullable=False)
    version = Column(Integer, nullable=False)
    action = Column(String, nullable=False)
    actor = Column(String, default="operator", nullable=False)
    snapshot_json = Column(Text, nullable=False)
    created_at = Column(String, nullable=False)


class CameraDB(Base):
    __tablename__ = "cameras"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True)
    site_id = Column(String, nullable=True, index=True)
    name = Column(String, nullable=False)
    site_name = Column(String, default="Main Facility", nullable=False)
    camera_group = Column(String, default="General", nullable=False)
    zone = Column(String, default="General", nullable=False)
    location = Column(String, default="", nullable=False)
    source_type = Column(String, default="rtsp", nullable=False)
    stream_url_enc = Column(Text, nullable=False)
    credentials_enc = Column(Text, nullable=True)
    resolution = Column(String, default="1280x720", nullable=False)
    target_fps = Column(Float, default=10.0, nullable=False)
    inference_config_json = Column(Text, nullable=True)
    calibration_json = Column(Text, nullable=True)
    status = Column(String, default="offline", nullable=False)
    maintenance_mode = Column(Boolean, default=False, nullable=False)
    fps = Column(Float, default=0.0, nullable=False)
    latency_ms = Column(Float, default=0.0, nullable=False)
    uptime_pct = Column(Float, default=100.0, nullable=False)
    reconnect_count = Column(Integer, default=0, nullable=False)
    last_error = Column(Text, nullable=True)
    last_seen_at = Column(String, nullable=True)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class AiUsageLogDB(Base):
    __tablename__ = "ai_usage_logs"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True, nullable=False)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    requested_model = Column(String, nullable=True)
    returned_model = Column(String, nullable=True)
    request_id = Column(String, nullable=True)
    operation = Column(String, default="generate", nullable=False)
    prompt_tokens = Column(Integer, default=0, nullable=False)
    completion_tokens = Column(Integer, default=0, nullable=False)
    total_tokens = Column(Integer, default=0, nullable=False)
    estimated_cost_usd = Column(Float, default=0.0, nullable=False)
    latency_ms = Column(Float, default=0.0, nullable=False)
    cached = Column(Boolean, default=False, nullable=False)
    circuit_state = Column(String, default="closed", nullable=False)
    status = Column(String, default="success", nullable=False)
    fallback_used = Column(Boolean, default=False, nullable=False)
    error_category = Column(String, nullable=True)
    created_at = Column(String, nullable=False)


class EndeeVectorDB(Base):
    __tablename__ = "endee_vectors"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True, nullable=False)
    vector_json = Column(Text, nullable=False)
    metadata_json = Column(Text, default="{}", nullable=False)
    text = Column(Text, nullable=False)
    created_at = Column(String, nullable=False)


class EdgeGatewayDB(Base):
    __tablename__ = "edge_gateways"
    id = Column(String, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True, nullable=False)
    site_name = Column(String, default="Main Facility", nullable=False)
    name = Column(String, nullable=False)
    gateway_version = Column(String, default="1.0.0-edge", nullable=False)
    runtime_backend = Column(String, default="pytorch_cpu", nullable=False)
    hardware_json = Column(Text, default="{}", nullable=False)
    status = Column(String, default="online", nullable=False)
    queue_depth = Column(Integer, default=0, nullable=False)
    cameras_count = Column(Integer, default=0, nullable=False)
    cpu_pct = Column(Float, default=0.0, nullable=False)
    ram_pct = Column(Float, default=0.0, nullable=False)
    gpu_name = Column(String, nullable=True)
    last_heartbeat_at = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class BillingEventDB(Base):
    __tablename__ = "billing_events"
    id = Column(Integer, primary_key=True, index=True)
    webhook_event_id = Column(String, unique=True, index=True, nullable=False)
    organization_id = Column(String, index=True, nullable=False)
    provider = Column(String, default="sandbox", nullable=False)
    event_type = Column(String, nullable=False)
    plan_tier = Column(String, nullable=False)
    amount_usd = Column(Float, default=0.0, nullable=False)
    status = Column(String, default="completed", nullable=False)
    payload_json = Column(Text, default="{}", nullable=False)
    created_at = Column(String, nullable=False)


class SecurityEventDB(Base):
    __tablename__ = "security_events"
    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(String, default="org-default", index=True, nullable=False)
    event_type = Column(String, index=True, nullable=False)
    severity = Column(String, default="medium", nullable=False)
    actor_email = Column(String, nullable=True)
    source_ip = Column(String, nullable=True)
    destination = Column(String, nullable=True)
    resource = Column(String, nullable=True)
    blocked = Column(Boolean, default=True, nullable=False)
    details_json = Column(Text, default="{}", nullable=False)
    created_at = Column(String, nullable=False)


def _apply_safe_migrations() -> None:
    """Add new columns to existing SQLite/Postgres tables non-destructively."""
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    def _add_missing(table: str, col_defs: Dict[str, str]) -> None:
        if table not in table_names:
            return
        existing = {c["name"] for c in inspector.get_columns(table)}
        with engine.begin() as conn:
            for col_name, ddl in col_defs.items():
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {ddl}"))

    _add_missing(
        "users",
        {
            "is_verified": "BOOLEAN DEFAULT 0",
            "verification_token": "VARCHAR",
            "is_platform_admin": "BOOLEAN DEFAULT 0",
        },
    )
    _add_missing(
        "events",
        {
            "organization_id": "VARCHAR DEFAULT 'org-default'",
            "site_id": "VARCHAR",
            "camera_id": "VARCHAR DEFAULT 'cam-main'",
            "site_name": "VARCHAR DEFAULT 'Main Facility'",
            "severity": "VARCHAR DEFAULT 'high'",
            "review_status": "VARCHAR DEFAULT 'pending_review'",
            "lifecycle_status": "VARCHAR DEFAULT 'pending_review'",
            "model_version": "VARCHAR DEFAULT 'yolov8n-coco-1.0'",
            "video_clip_path": "VARCHAR",
            "assigned_to": "VARCHAR",
            "resolution_notes": "TEXT",
            "resolved_at": "VARCHAR",
            "idempotency_key": "VARCHAR",
        },
    )
    _add_missing("incident_intelligence", {"organization_id": "VARCHAR DEFAULT 'org-default'"})
    _add_missing("safety_rules", {"organization_id": "VARCHAR DEFAULT 'org-default'", "site_id": "VARCHAR"})
    _add_missing("cameras", {"organization_id": "VARCHAR DEFAULT 'org-default'", "site_id": "VARCHAR"})
    _add_missing("notification_logs", {"organization_id": "VARCHAR DEFAULT 'org-default'"})
    _add_missing(
        "users",
        {
            "mfa_enabled": "BOOLEAN DEFAULT 0",
            "mfa_secret_enc": "VARCHAR",
        },
    )
    _add_missing(
        "organizations",
        {
            "ai_mode": "VARCHAR DEFAULT 'privacy_redacted_cloud'",
            "ai_kill_switch": "BOOLEAN DEFAULT 0",
        },
    )
    _add_missing(
        "ai_usage_logs",
        {
            "requested_model": "VARCHAR",
            "returned_model": "VARCHAR",
            "request_id": "VARCHAR",
            "status": "VARCHAR DEFAULT 'success'",
            "fallback_used": "BOOLEAN DEFAULT 0",
            "error_category": "VARCHAR",
        },
    )


def init_db():
    """Creates the tables if they don't exist and applies safe column migrations."""
    Base.metadata.create_all(bind=engine)
    _apply_safe_migrations()
    print("✅ Database initialized")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def add_event_to_db(
    event_type: str,
    path: str,
    track_ids: List[Any],
    camera_id: str = "cam-main",
    site_name: str = "Main Facility",
    severity: str = "high",
    model_version: str = "yolov8n-coco-1.0",
    video_clip_path: Optional[str] = None,
    lifecycle_status: str = "pending_review",
    organization_id: str = "org-default",
    site_id: Optional[str] = None,
) -> int:
    """Saves a new event and returns its primary key ID."""
    db = SessionLocal()
    try:
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tracks_str = ",".join(map(str, track_ids))
        event = EventDB(
            organization_id=organization_id,
            site_id=site_id,
            type=event_type,
            timestamp=now,
            path=path,
            track_ids=tracks_str,
            camera_id=camera_id,
            site_name=site_name,
            severity=severity,
            review_status="pending_review",
            lifecycle_status=lifecycle_status,
            model_version=model_version,
            video_clip_path=video_clip_path,
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        return event.id
    finally:
        db.close()


def _serialize_intel_row(row: IncidentIntelligenceDB) -> Dict[str, Any]:
    parsed_analysis = None
    if row.analysis_json:
        try:
            parsed_analysis = json.loads(row.analysis_json)
        except Exception:
            parsed_analysis = None
    return {
        "id": row.id,
        "organization_id": row.organization_id or "org-default",
        "event_id": row.event_id,
        "camera_id": row.camera_id or "cam-main",
        "event_type": row.event_type,
        "status": row.status,
        "review_status": row.review_status or "pending_review",
        "reviewed_by": row.reviewed_by,
        "review_notes": row.review_notes,
        "provider": row.provider,
        "model": row.model,
        "fallback_used": bool(row.fallback_used),
        "latency_ms": row.latency_ms,
        "redacted_snapshot_path": row.redacted_snapshot_path,
        "raw_snapshot_path": row.raw_snapshot_path,
        "redaction_applied": bool(row.redaction_applied),
        "analysis": parsed_analysis,
        "error_message": row.error_message,
        "retention_expires_at": row.retention_expires_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def get_all_events(organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetches event history along with any linked incident intelligence metadata."""
    db = SessionLocal()
    try:
        ev_q = db.query(EventDB)
        intel_q = db.query(IncidentIntelligenceDB)
        if organization_id is not None:
            ev_q = ev_q.filter(EventDB.organization_id == organization_id)
            intel_q = intel_q.filter(IncidentIntelligenceDB.organization_id == organization_id)

        events = ev_q.order_by(EventDB.id.desc()).all()
        intel_rows = intel_q.all()
        intel_by_event = {row.event_id: _serialize_intel_row(row) for row in intel_rows if row.event_id is not None}

        results = []
        for row in events:
            clean_path = row.path.replace("\\", "/")
            results.append(
                {
                    "id": row.id,
                    "organization_id": row.organization_id or "org-default",
                    "site_id": row.site_id,
                    "type": row.type,
                    "timestamp": row.timestamp,
                    "path": clean_path,
                    "file": clean_path.split("/")[-1],
                    "tracks": row.track_ids.split(",") if row.track_ids else [],
                    "camera_id": row.camera_id or "cam-main",
                    "site_name": row.site_name or "Main Facility",
                    "severity": row.severity or "high",
                    "review_status": row.review_status or "pending_review",
                    "lifecycle_status": row.lifecycle_status or "pending_review",
                    "model_version": row.model_version or "yolov8n-coco-1.0",
                    "video_clip_path": row.video_clip_path,
                    "assigned_to": row.assigned_to,
                    "resolution_notes": row.resolution_notes,
                    "resolved_at": row.resolved_at,
                    "intelligence": intel_by_event.get(row.id),
                }
            )
        return results
    finally:
        db.close()


def get_event_by_id(event_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Fetches a single event by ID (optionally scoped to organization_id)."""
    db = SessionLocal()
    try:
        q = db.query(EventDB).filter(EventDB.id == event_id)
        if organization_id is not None:
            q = q.filter(EventDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        clean_path = row.path.replace("\\", "/")
        return {
            "id": row.id,
            "organization_id": row.organization_id or "org-default",
            "site_id": row.site_id,
            "type": row.type,
            "timestamp": row.timestamp,
            "path": clean_path,
            "file": clean_path.split("/")[-1],
            "tracks": row.track_ids.split(",") if row.track_ids else [],
            "camera_id": row.camera_id or "cam-main",
            "review_status": row.review_status or "pending_review",
        }
    finally:
        db.close()


def create_intelligence_record(
    event_type: str,
    camera_id: str = "cam-main",
    event_id: Optional[int] = None,
    raw_snapshot_path: Optional[str] = None,
    status: str = "queued",
    retention_days: int = 90,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    """Create a new IncidentIntelligenceDB record."""
    db = SessionLocal()
    try:
        now = _utcnow_iso()
        expires = (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=retention_days)
        ).isoformat()
        row = IncidentIntelligenceDB(
            organization_id=organization_id,
            event_id=event_id,
            camera_id=camera_id,
            event_type=event_type,
            status=status,
            review_status="pending_review",
            raw_snapshot_path=raw_snapshot_path,
            retention_expires_at=expires,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_intel_row(row)
    finally:
        db.close()


def update_intelligence_record(
    intel_id: int,
    *,
    status: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    fallback_used: Optional[bool] = None,
    latency_ms: Optional[float] = None,
    redacted_snapshot_path: Optional[str] = None,
    redaction_applied: Optional[bool] = None,
    analysis: Optional[Dict[str, Any]] = None,
    error_message: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update fields on an IncidentIntelligenceDB record."""
    db = SessionLocal()
    try:
        row = db.query(IncidentIntelligenceDB).filter(IncidentIntelligenceDB.id == intel_id).first()
        if not row:
            return None
        if status is not None:
            row.status = status
        if provider is not None:
            row.provider = provider
        if model is not None:
            row.model = model
        if fallback_used is not None:
            row.fallback_used = fallback_used
        if latency_ms is not None:
            row.latency_ms = latency_ms
        if redacted_snapshot_path is not None:
            row.redacted_snapshot_path = redacted_snapshot_path
        if redaction_applied is not None:
            row.redaction_applied = redaction_applied
        if analysis is not None:
            row.analysis_json = json.dumps(analysis)
        if error_message is not None:
            row.error_message = error_message
        row.updated_at = _utcnow_iso()
        db.commit()
        db.refresh(row)
        return _serialize_intel_row(row)
    finally:
        db.close()


def get_intelligence_records(limit: int = 50, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return latest incident intelligence records."""
    db = SessionLocal()
    try:
        q = db.query(IncidentIntelligenceDB)
        if organization_id is not None:
            q = q.filter(IncidentIntelligenceDB.organization_id == organization_id)
        rows = q.order_by(IncidentIntelligenceDB.id.desc()).limit(limit).all()
        return [_serialize_intel_row(r) for r in rows]
    finally:
        db.close()


def get_intelligence_by_id(intel_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(IncidentIntelligenceDB).filter(IncidentIntelligenceDB.id == intel_id)
        if organization_id is not None:
            q = q.filter(IncidentIntelligenceDB.organization_id == organization_id)
        row = q.first()
        return _serialize_intel_row(row) if row else None
    finally:
        db.close()


def get_intelligence_by_event_id(event_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(IncidentIntelligenceDB).filter(IncidentIntelligenceDB.event_id == event_id)
        if organization_id is not None:
            q = q.filter(IncidentIntelligenceDB.organization_id == organization_id)
        row = q.order_by(IncidentIntelligenceDB.id.desc()).first()
        return _serialize_intel_row(row) if row else None
    finally:
        db.close()


def update_intelligence_review(
    intel_id: int,
    review_status: str,
    reviewer: str,
    notes: Optional[str] = None,
    organization_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Persist human-operator review status onto intelligence and linked event."""
    db = SessionLocal()
    try:
        q = db.query(IncidentIntelligenceDB).filter(IncidentIntelligenceDB.id == intel_id)
        if organization_id is not None:
            q = q.filter(IncidentIntelligenceDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        row.review_status = review_status
        row.reviewed_by = reviewer
        row.review_notes = notes
        row.updated_at = _utcnow_iso()

        if row.event_id is not None:
            ev = db.query(EventDB).filter(EventDB.id == row.event_id).first()
            if ev:
                ev.review_status = review_status

        db.commit()
        db.refresh(row)
        return _serialize_intel_row(row)
    finally:
        db.close()


def purge_expired_intelligence_records() -> int:
    """Remove expired incident intelligence records past retention_expires_at."""
    db = SessionLocal()
    try:
        now = _utcnow_iso()
        rows = db.query(IncidentIntelligenceDB).all()
        deleted = 0
        for row in rows:
            if row.retention_expires_at and row.retention_expires_at < now:
                db.delete(row)
                deleted += 1
        db.commit()
        return deleted
    finally:
        db.close()


def _serialize_camera_row(row: CameraDB, include_decrypted_url: bool = False) -> Dict[str, Any]:
    raw_url = decrypt_secret(row.stream_url_enc) or ""
    inference_cfg = {}
    if row.inference_config_json:
        try:
            inference_cfg = json.loads(row.inference_config_json)
        except Exception:
            inference_cfg = {}
    calibration = {}
    if row.calibration_json:
        try:
            calibration = json.loads(row.calibration_json)
        except Exception:
            calibration = {}

    data: Dict[str, Any] = {
        "id": row.id,
        "organization_id": row.organization_id or "org-default",
        "site_id": row.site_id,
        "name": row.name,
        "site_name": row.site_name,
        "camera_group": row.camera_group,
        "zone": row.zone,
        "location": row.location,
        "source_type": row.source_type,
        "masked_stream_url": mask_stream_url(raw_url),
        "has_credentials": bool(row.credentials_enc),
        "resolution": row.resolution,
        "target_fps": row.target_fps,
        "inference_config": inference_cfg,
        "calibration": calibration,
        "status": "maintenance" if row.maintenance_mode else row.status,
        "maintenance_mode": bool(row.maintenance_mode),
        "fps": round(float(row.fps or 0.0), 2),
        "latency_ms": round(float(row.latency_ms or 0.0), 2),
        "uptime_pct": round(float(row.uptime_pct if row.uptime_pct is not None else 100.0), 2),
        "reconnect_count": int(row.reconnect_count or 0),
        "last_error": row.last_error,
        "last_seen_at": row.last_seen_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if include_decrypted_url:
        data["_decrypted_stream_url"] = raw_url
    return data


def create_camera_db(
    *,
    name: str,
    source_type: str,
    stream_url: str,
    site_name: str = "Main Facility",
    camera_group: str = "General",
    zone: str = "General",
    location: str = "",
    credentials: Optional[Dict[str, str]] = None,
    resolution: str = "1280x720",
    target_fps: float = 10.0,
    inference_config: Optional[Dict[str, Any]] = None,
    calibration: Optional[Dict[str, Any]] = None,
    maintenance_mode: bool = False,
    camera_id: Optional[str] = None,
    organization_id: str = "org-default",
    site_id: Optional[str] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == organization_id).first()
        if org is not None:
            cam_count = db.query(CameraDB).filter(CameraDB.organization_id == organization_id).count()
            if cam_count >= int(org.camera_quota):
                raise ValueError(
                    f"Camera quota reached ({cam_count}/{org.camera_quota}) for plan '{org.plan_tier}'."
                )

        now = _utcnow_iso()
        cid = camera_id or f"cam-{uuid.uuid4().hex[:8]}"
        row = CameraDB(
            id=cid,
            organization_id=organization_id,
            site_id=site_id,
            name=name,
            site_name=site_name,
            camera_group=camera_group,
            zone=zone,
            location=location,
            source_type=source_type,
            stream_url_enc=encrypt_secret(stream_url) or "",
            credentials_enc=encrypt_secret(json.dumps(credentials)) if credentials else None,
            resolution=resolution,
            target_fps=target_fps,
            inference_config_json=json.dumps(inference_config or {}),
            calibration_json=json.dumps(calibration or {}),
            status="maintenance" if maintenance_mode else "offline",
            maintenance_mode=maintenance_mode,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_camera_row(row)
    finally:
        db.close()


def list_cameras_db(organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(CameraDB)
        if organization_id is not None:
            q = q.filter(CameraDB.organization_id == organization_id)
        rows = q.order_by(CameraDB.created_at.desc()).all()
        return [_serialize_camera_row(r) for r in rows]
    finally:
        db.close()


def get_camera_db(
    camera_id: str,
    include_decrypted_url: bool = False,
    organization_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(CameraDB).filter(CameraDB.id == camera_id)
        if organization_id is not None:
            q = q.filter(CameraDB.organization_id == organization_id)
        row = q.first()
        return _serialize_camera_row(row, include_decrypted_url=include_decrypted_url) if row else None
    finally:
        db.close()


def update_camera_db(camera_id: str, organization_id: Optional[str] = None, **fields: Any) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(CameraDB).filter(CameraDB.id == camera_id)
        if organization_id is not None:
            q = q.filter(CameraDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        if "stream_url" in fields and fields["stream_url"] is not None:
            row.stream_url_enc = encrypt_secret(fields.pop("stream_url")) or row.stream_url_enc
        if "credentials" in fields:
            creds = fields.pop("credentials")
            row.credentials_enc = encrypt_secret(json.dumps(creds)) if creds else None
        if "inference_config" in fields and fields["inference_config"] is not None:
            row.inference_config_json = json.dumps(fields.pop("inference_config"))
        if "calibration" in fields and fields["calibration"] is not None:
            row.calibration_json = json.dumps(fields.pop("calibration"))
        for k, v in fields.items():
            if v is not None and hasattr(row, k):
                setattr(row, k, v)
        if row.maintenance_mode:
            row.status = "maintenance"
        row.updated_at = _utcnow_iso()
        db.commit()
        db.refresh(row)
        return _serialize_camera_row(row)
    finally:
        db.close()


def update_camera_health_db(
    camera_id: str,
    *,
    status: str,
    fps: float,
    latency_ms: float,
    uptime_pct: float,
    reconnect_count: int,
    last_error: Optional[str] = None,
) -> None:
    db = SessionLocal()
    try:
        row = db.query(CameraDB).filter(CameraDB.id == camera_id).first()
        if not row:
            return
        row.status = "maintenance" if row.maintenance_mode else status
        row.fps = fps
        row.latency_ms = latency_ms
        row.uptime_pct = uptime_pct
        row.reconnect_count = reconnect_count
        row.last_error = last_error
        if status == "online":
            row.last_seen_at = _utcnow_iso()
        row.updated_at = _utcnow_iso()
        db.commit()
    finally:
        db.close()


def delete_camera_db(camera_id: str, organization_id: Optional[str] = None) -> bool:
    db = SessionLocal()
    try:
        q = db.query(CameraDB).filter(CameraDB.id == camera_id)
        if organization_id is not None:
            q = q.filter(CameraDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return False
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()


def _serialize_rule_row(row: SafetyRuleDB) -> Dict[str, Any]:
    return {
        "id": row.id,
        "organization_id": row.organization_id or "org-default",
        "site_id": row.site_id,
        "camera_id": row.camera_id,
        "site_name": row.site_name,
        "name": row.name,
        "description": row.description,
        "rule_type": row.rule_type,
        "plugin_id": row.plugin_id,
        "geometry": json.loads(row.geometry_json or "{}"),
        "classes": json.loads(row.classes_json or "[]"),
        "min_duration_seconds": float(row.min_duration_seconds),
        "confidence_threshold": float(row.confidence_threshold),
        "cooldown_seconds": float(row.cooldown_seconds),
        "schedule": json.loads(row.schedule_json or "{}"),
        "severity": row.severity,
        "recipients": json.loads(row.recipients_json or "[]"),
        "escalation_policy": json.loads(row.escalation_policy_json or "{}"),
        "calibration": json.loads(row.calibration_json or "{}") if row.calibration_json else None,
        "version": int(row.version),
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _record_rule_audit(db, rule_dict: Dict[str, Any], action: str, actor: str = "operator") -> None:
    audit = RuleAuditLogDB(
        rule_id=rule_dict["id"],
        version=rule_dict["version"],
        action=action,
        actor=actor,
        snapshot_json=json.dumps(rule_dict),
        created_at=_utcnow_iso(),
    )
    db.add(audit)


def create_rule_db(
    *,
    camera_id: str,
    name: str,
    rule_type: str,
    plugin_id: str,
    geometry: Dict[str, Any],
    classes: List[str],
    min_duration_seconds: float = 1.0,
    confidence_threshold: float = 0.45,
    cooldown_seconds: float = 10.0,
    schedule: Optional[Dict[str, Any]] = None,
    severity: str = "high",
    recipients: Optional[List[str]] = None,
    escalation_policy: Optional[Dict[str, Any]] = None,
    calibration: Optional[Dict[str, Any]] = None,
    description: str = "",
    site_name: str = "Main Facility",
    enabled: bool = True,
    actor: str = "operator",
    organization_id: str = "org-default",
    site_id: Optional[str] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        now = _utcnow_iso()
        rid = f"rule-{uuid.uuid4().hex[:8]}"
        row = SafetyRuleDB(
            id=rid,
            organization_id=organization_id,
            site_id=site_id,
            camera_id=camera_id,
            site_name=site_name,
            name=name,
            description=description,
            rule_type=rule_type,
            plugin_id=plugin_id,
            geometry_json=json.dumps(geometry),
            classes_json=json.dumps(classes),
            min_duration_seconds=min_duration_seconds,
            confidence_threshold=confidence_threshold,
            cooldown_seconds=cooldown_seconds,
            schedule_json=json.dumps(schedule or {"mode": "always"}),
            severity=severity,
            recipients_json=json.dumps(recipients or []),
            escalation_policy_json=json.dumps(escalation_policy or {}),
            calibration_json=json.dumps(calibration) if calibration else None,
            version=1,
            enabled=enabled,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.flush()
        serialized = _serialize_rule_row(row)
        _record_rule_audit(db, serialized, action="created", actor=actor)
        db.commit()
        return serialized
    finally:
        db.close()


def list_rules_db(
    camera_id: Optional[str] = None,
    enabled_only: bool = False,
    organization_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        query = db.query(SafetyRuleDB)
        if organization_id is not None:
            query = query.filter(SafetyRuleDB.organization_id == organization_id)
        if camera_id:
            query = query.filter(SafetyRuleDB.camera_id == camera_id)
        if enabled_only:
            query = query.filter(SafetyRuleDB.enabled.is_(True))
        rows = query.order_by(SafetyRuleDB.created_at.desc()).all()
        return [_serialize_rule_row(r) for r in rows]
    finally:
        db.close()


def get_rule_db(rule_id: str, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(SafetyRuleDB).filter(SafetyRuleDB.id == rule_id)
        if organization_id is not None:
            q = q.filter(SafetyRuleDB.organization_id == organization_id)
        row = q.first()
        return _serialize_rule_row(row) if row else None
    finally:
        db.close()


def update_rule_db(
    rule_id: str,
    actor: str = "operator",
    action: str = "updated",
    organization_id: Optional[str] = None,
    **fields: Any,
) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(SafetyRuleDB).filter(SafetyRuleDB.id == rule_id)
        if organization_id is not None:
            q = q.filter(SafetyRuleDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        json_map = {
            "geometry": "geometry_json",
            "classes": "classes_json",
            "schedule": "schedule_json",
            "recipients": "recipients_json",
            "escalation_policy": "escalation_policy_json",
            "calibration": "calibration_json",
        }
        for key, value in fields.items():
            if value is None:
                continue
            if key in json_map:
                setattr(row, json_map[key], json.dumps(value))
            elif hasattr(row, key):
                setattr(row, key, value)
        row.version = int(row.version) + 1
        row.updated_at = _utcnow_iso()
        serialized = _serialize_rule_row(row)
        _record_rule_audit(db, serialized, action=action, actor=actor)
        db.commit()
        return serialized
    finally:
        db.close()


def delete_rule_db(rule_id: str, actor: str = "operator", organization_id: Optional[str] = None) -> bool:
    db = SessionLocal()
    try:
        q = db.query(SafetyRuleDB).filter(SafetyRuleDB.id == rule_id)
        if organization_id is not None:
            q = q.filter(SafetyRuleDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return False
        serialized = _serialize_rule_row(row)
        _record_rule_audit(db, serialized, action="deleted", actor=actor)
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()


def get_rule_history_db(rule_id: str, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        if organization_id is not None:
            rule_row = db.query(SafetyRuleDB).filter(SafetyRuleDB.id == rule_id).first()
            if rule_row and rule_row.organization_id != organization_id:
                return []
        rows = (
            db.query(RuleAuditLogDB)
            .filter(RuleAuditLogDB.rule_id == rule_id)
            .order_by(RuleAuditLogDB.id.desc())
            .all()
        )
        res = []
        for r in rows:
            snap = json.loads(r.snapshot_json)
            if organization_id is not None and snap.get("organization_id", "org-default") != organization_id:
                continue
            res.append(
                {
                    "id": r.id,
                    "rule_id": r.rule_id,
                    "version": r.version,
                    "action": r.action,
                    "actor": r.actor,
                    "snapshot": snap,
                    "created_at": r.created_at,
                }
            )
        return res
    finally:
        db.close()


VALID_INCIDENT_LIFECYCLE = {
    "detected",
    "pending_review",
    "confirmed",
    "assigned",
    "in_progress",
    "resolved",
    "archived",
    "false_positive",
}


def list_incidents_db(
    *,
    organization_id: Optional[str] = None,
    lifecycle_status: Optional[str] = None,
    severity: Optional[str] = None,
    camera_id: Optional[str] = None,
    site_name: Optional[str] = None,
    event_type: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    """Query incidents with structured filters and linked intelligence."""
    all_items = get_all_events(organization_id=organization_id)
    filtered = []
    search_l = search.lower().strip() if search else None
    for item in all_items:
        if lifecycle_status and item["lifecycle_status"] != lifecycle_status:
            continue
        if severity and item["severity"] != severity:
            continue
        if camera_id and item["camera_id"] != camera_id:
            continue
        if site_name and item["site_name"] != site_name:
            continue
        if event_type and item["type"] != event_type:
            continue
        if search_l:
            blob = f"{item['type']} {item['camera_id']} {item['site_name']} {item.get('resolution_notes') or ''}".lower()
            intel_sum = ((item.get("intelligence") or {}).get("analysis") or {}).get("incident_summary", "").lower()
            if search_l not in blob and search_l not in intel_sum:
                continue
        filtered.append(item)
        if len(filtered) >= limit:
            break
    return filtered


def add_incident_comment_db(
    event_id: int,
    *,
    actor: str,
    comment: str,
    action_type: str = "comment",
    metadata: Optional[Dict[str, Any]] = None,
    organization_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(EventDB).filter(EventDB.id == event_id)
        if organization_id is not None:
            q = q.filter(EventDB.organization_id == organization_id)
        ev = q.first()
        if not ev:
            return None
        row = IncidentCommentDB(
            event_id=event_id,
            actor=actor,
            action_type=action_type,
            comment=comment,
            metadata_json=json.dumps(metadata or {}),
            created_at=_utcnow_iso(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "event_id": row.event_id,
            "actor": row.actor,
            "action_type": row.action_type,
            "comment": row.comment,
            "metadata": json.loads(row.metadata_json or "{}"),
            "created_at": row.created_at,
        }
    finally:
        db.close()


def transition_incident_db(
    event_id: int,
    *,
    lifecycle_status: str,
    actor: str = "operator",
    assigned_to: Optional[str] = None,
    resolution_notes: Optional[str] = None,
    comment: Optional[str] = None,
    organization_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if lifecycle_status not in VALID_INCIDENT_LIFECYCLE:
        raise ValueError(f"Unsupported lifecycle status: {lifecycle_status}")
    db = SessionLocal()
    try:
        q = db.query(EventDB).filter(EventDB.id == event_id)
        if organization_id is not None:
            q = q.filter(EventDB.organization_id == organization_id)
        ev = q.first()
        if not ev:
            return None
        prev_status = ev.lifecycle_status or "pending_review"
        ev.lifecycle_status = lifecycle_status
        if lifecycle_status in {"confirmed", "false_positive"}:
            ev.review_status = lifecycle_status
        elif lifecycle_status == "resolved":
            ev.resolved_at = _utcnow_iso()
            if ev.review_status == "pending_review":
                ev.review_status = "confirmed"

        if assigned_to is not None:
            ev.assigned_to = assigned_to
        if resolution_notes is not None:
            ev.resolution_notes = resolution_notes

        # Sync review_status onto latest linked intelligence record
        intel = (
            db.query(IncidentIntelligenceDB)
            .filter(IncidentIntelligenceDB.event_id == event_id)
            .order_by(IncidentIntelligenceDB.id.desc())
            .first()
        )
        if intel and lifecycle_status in {"confirmed", "false_positive"}:
            intel.review_status = lifecycle_status
            intel.reviewed_by = actor
            intel.updated_at = _utcnow_iso()

        note = comment or f"Lifecycle transitioned from {prev_status} to {lifecycle_status}"
        if assigned_to:
            note += f" (assigned to {assigned_to})"

        db.add(
            IncidentCommentDB(
                event_id=event_id,
                actor=actor,
                action_type="status_change",
                comment=note,
                metadata_json=json.dumps({"from": prev_status, "to": lifecycle_status, "assigned_to": assigned_to}),
                created_at=_utcnow_iso(),
            )
        )
        db.commit()
        return get_incident_detail_db(event_id, organization_id=organization_id)
    finally:
        db.close()


def get_incident_detail_db(event_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(EventDB).filter(EventDB.id == event_id)
        if organization_id is not None:
            q = q.filter(EventDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        clean_path = row.path.replace("\\", "/")
        comments = (
            db.query(IncidentCommentDB)
            .filter(IncidentCommentDB.event_id == event_id)
            .order_by(IncidentCommentDB.id.asc())
            .all()
        )
        notifs = (
            db.query(NotificationLogDB)
            .filter(NotificationLogDB.event_id == event_id)
            .order_by(NotificationLogDB.id.desc())
            .all()
        )
        intel = get_intelligence_by_event_id(event_id, organization_id=organization_id)
        return {
            "id": row.id,
            "organization_id": row.organization_id or "org-default",
            "site_id": row.site_id,
            "type": row.type,
            "timestamp": row.timestamp,
            "path": clean_path,
            "file": clean_path.split("/")[-1],
            "tracks": row.track_ids.split(",") if row.track_ids else [],
            "camera_id": row.camera_id or "cam-main",
            "site_name": row.site_name or "Main Facility",
            "severity": row.severity or "high",
            "review_status": row.review_status or "pending_review",
            "lifecycle_status": row.lifecycle_status or "pending_review",
            "model_version": row.model_version or "yolov8n-coco-1.0",
            "video_clip_path": row.video_clip_path,
            "assigned_to": row.assigned_to,
            "resolution_notes": row.resolution_notes,
            "resolved_at": row.resolved_at,
            "intelligence": intel,
            "timeline": [
                {
                    "id": c.id,
                    "actor": c.actor,
                    "action_type": c.action_type,
                    "comment": c.comment,
                    "metadata": json.loads(c.metadata_json or "{}"),
                    "created_at": c.created_at,
                }
                for c in comments
            ],
            "notifications": [
                {
                    "id": n.id,
                    "channel": n.channel,
                    "recipient": n.recipient,
                    "severity": n.severity,
                    "status": n.status,
                    "attempts": n.attempts,
                    "error_message": n.error_message,
                    "acknowledged": bool(n.acknowledged),
                    "created_at": n.created_at,
                }
                for n in notifs
            ],
        }
    finally:
        db.close()


def export_verified_feedback_dataset_db(organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Export strictly human-verified incident records for offline evaluation/retraining.
    Unverified 'detected' or 'pending_review' records are excluded.
    """
    items = get_all_events(organization_id=organization_id)
    verified_states = {"confirmed", "resolved", "archived", "false_positive"}
    dataset: List[Dict[str, Any]] = []
    for item in items:
        status = item.get("lifecycle_status")
        rev = item.get("review_status")
        if status not in verified_states and rev not in {"confirmed", "false_positive"}:
            continue
        is_false_positive = status == "false_positive" or rev == "false_positive"
        intel = item.get("intelligence") or {}
        dataset.append(
            {
                "event_id": item["id"],
                "event_type": item["type"],
                "camera_id": item["camera_id"],
                "site_name": item["site_name"],
                "model_version": item["model_version"],
                "human_label": "false_positive" if is_false_positive else "true_positive",
                "lifecycle_status": status,
                "snapshot_path": intel.get("redacted_snapshot_path") or item["path"],
                "ai_summary": ((intel.get("analysis") or {}).get("incident_summary")),
                "timestamp": item["timestamp"],
            }
        )
    return dataset


def create_notification_log_db(
    *,
    event_id: Optional[int],
    channel: str,
    recipient: str,
    severity: str,
    status: str,
    attempts: int = 1,
    error_message: Optional[str] = None,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        row = NotificationLogDB(
            organization_id=organization_id,
            event_id=event_id,
            channel=channel,
            recipient=recipient,
            severity=severity,
            status=status,
            attempts=attempts,
            error_message=error_message,
            acknowledged=False,
            created_at=_utcnow_iso(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "organization_id": row.organization_id or "org-default",
            "event_id": row.event_id,
            "channel": row.channel,
            "recipient": row.recipient,
            "severity": row.severity,
            "status": row.status,
            "attempts": row.attempts,
            "error_message": row.error_message,
            "acknowledged": bool(row.acknowledged),
            "created_at": row.created_at,
        }
    finally:
        db.close()


def list_notification_logs_db(limit: int = 100, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(NotificationLogDB)
        if organization_id is not None:
            q = q.filter(NotificationLogDB.organization_id == organization_id)
        rows = q.order_by(NotificationLogDB.id.desc()).limit(limit).all()
        return [
            {
                "id": r.id,
                "organization_id": r.organization_id or "org-default",
                "event_id": r.event_id,
                "channel": r.channel,
                "recipient": r.recipient,
                "severity": r.severity,
                "status": r.status,
                "attempts": r.attempts,
                "error_message": r.error_message,
                "acknowledged": bool(r.acknowledged),
                "created_at": r.created_at,
            }
            for r in rows
        ]
    finally:
        db.close()


def acknowledge_notification_db(notif_id: int, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(NotificationLogDB).filter(NotificationLogDB.id == notif_id)
        if organization_id is not None:
            q = q.filter(NotificationLogDB.organization_id == organization_id)
        row = q.first()
        if not row:
            return None
        row.acknowledged = True
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "organization_id": row.organization_id or "org-default",
            "event_id": row.event_id,
            "channel": row.channel,
            "recipient": row.recipient,
            "severity": row.severity,
            "status": row.status,
            "acknowledged": True,
            "created_at": row.created_at,
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Phase 3: AI Usage & Cost Ledger, Persistent Endee Vectors, Hybrid Search & Analytics
# ---------------------------------------------------------------------------

def record_ai_usage_db(
    *,
    organization_id: str = "org-default",
    provider: str,
    model: str,
    requested_model: Optional[str] = None,
    returned_model: Optional[str] = None,
    request_id: Optional[str] = None,
    operation: str = "generate",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
    latency_ms: float = 0.0,
    cached: bool = False,
    circuit_state: str = "closed",
    status: str = "success",
    fallback_used: bool = False,
    error_category: Optional[str] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        row = AiUsageLogDB(
            organization_id=organization_id or DEFAULT_ORG_ID,
            provider=provider,
            model=model,
            requested_model=requested_model or model,
            returned_model=returned_model,
            request_id=request_id,
            operation=operation,
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            total_tokens=int(total_tokens),
            estimated_cost_usd=float(estimated_cost_usd),
            latency_ms=float(latency_ms),
            cached=bool(cached),
            circuit_state=circuit_state,
            status=status,
            fallback_used=bool(fallback_used),
            error_category=error_category,
            created_at=_utcnow_iso(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "organization_id": row.organization_id,
            "provider": row.provider,
            "model": row.model,
            "requested_model": row.requested_model or row.model,
            "returned_model": row.returned_model,
            "request_id": row.request_id,
            "operation": row.operation,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "total_tokens": row.total_tokens,
            "estimated_cost_usd": round(row.estimated_cost_usd, 6),
            "latency_ms": round(row.latency_ms, 2),
            "cached": bool(row.cached),
            "circuit_state": row.circuit_state,
            "status": row.status or "success",
            "fallback_used": bool(row.fallback_used),
            "error_category": row.error_category,
            "created_at": row.created_at,
        }
    finally:
        db.close()


def get_system_ai_status_db(organization_id: Optional[str] = None) -> Dict[str, Any]:
    """Return aggregated AI observability stats without exposing secrets or prompts."""
    db = SessionLocal()
    try:
        query = db.query(AiUsageLogDB)
        if organization_id:
            query = query.filter(AiUsageLogDB.organization_id == organization_id)
        rows = query.order_by(AiUsageLogDB.id.desc()).all()

        success_rows = [r for r in rows if (r.status or "success") == "success"]
        failed_rows = [r for r in rows if (r.status or "success") != "success"]
        total_req = len(rows)
        total_ok = len(success_rows)
        total_fail = len(failed_rows)
        latencies = [float(r.latency_ms) for r in success_rows if not r.cached and r.latency_ms > 0]
        avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

        recent_events = [
            {
                "id": r.id,
                "provider": r.provider,
                "requested_model": r.requested_model or r.model,
                "returned_model": r.returned_model or r.model,
                "request_id": r.request_id,
                "operation": r.operation,
                "latency_ms": round(float(r.latency_ms), 2),
                "total_tokens": int(r.total_tokens),
                "status": r.status or "success",
                "fallback_used": bool(r.fallback_used),
                "error_category": r.error_category,
                "cached": bool(r.cached),
                "timestamp": r.created_at,
            }
            for r in rows[:15]
        ]

        return {
            "total_requests": total_req,
            "total_successful_requests": total_ok,
            "total_failed_requests": total_fail,
            "success_rate_pct": round((total_ok / total_req) * 100.0, 1) if total_req else 0.0,
            "avg_latency_ms": avg_latency,
            "last_successful_inference_at": success_rows[0].created_at if success_rows else None,
            "last_successful_provider": success_rows[0].provider if success_rows else None,
            "last_successful_model": (success_rows[0].returned_model or success_rows[0].model) if success_rows else None,
            "last_failed_at": failed_rows[0].created_at if failed_rows else None,
            "last_error_category": failed_rows[0].error_category if failed_rows else None,
            "recent_inference_events": recent_events,
        }
    finally:
        db.close()


def get_ai_usage_summary_db(organization_id: str, days: int = 30) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat()
        all_rows = (
            db.query(AiUsageLogDB)
            .filter(
                AiUsageLogDB.organization_id == organization_id,
                AiUsageLogDB.created_at >= cutoff,
            )
            .order_by(AiUsageLogDB.id.desc())
            .all()
        )
        rows = [r for r in all_rows if (r.status or "success") == "success"]
        failed_requests = len(all_rows) - len(rows)
        total_requests = len(rows)
        cache_hits = sum(1 for r in rows if r.cached)
        prompt_tokens = sum(r.prompt_tokens for r in rows)
        completion_tokens = sum(r.completion_tokens for r in rows)
        total_tokens = sum(r.total_tokens for r in rows)
        total_cost = round(sum(r.estimated_cost_usd for r in rows), 6)
        by_provider: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            bucket = by_provider.setdefault(
                r.provider,
                {"requests": 0, "tokens": 0, "cost_usd": 0.0, "cache_hits": 0},
            )
            bucket["requests"] += 1
            bucket["tokens"] += r.total_tokens
            bucket["cost_usd"] = round(bucket["cost_usd"] + r.estimated_cost_usd, 6)
            if r.cached:
                bucket["cache_hits"] += 1
        return {
            "organization_id": organization_id,
            "window_days": days,
            "total_requests": total_requests,
            "failed_requests": failed_requests,
            "cache_hits": cache_hits,
            "cache_hit_rate": round((cache_hits / total_requests) * 100.0, 1) if total_requests else 0.0,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": total_cost,
            "by_provider": by_provider,
        }
    finally:
        db.close()


def save_endee_vector_db(
    *,
    record_id: str,
    organization_id: str,
    vector: List[float],
    metadata: Dict[str, Any],
    text: str,
) -> None:
    db = SessionLocal()
    try:
        db.add(
            EndeeVectorDB(
                id=record_id,
                organization_id=organization_id or DEFAULT_ORG_ID,
                vector_json=json.dumps([float(v) for v in vector]),
                metadata_json=json.dumps(metadata or {}),
                text=text,
                created_at=_utcnow_iso(),
            )
        )
        db.commit()
    finally:
        db.close()


def query_endee_vectors_db(organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(EndeeVectorDB)
        if organization_id is not None:
            q = q.filter(EndeeVectorDB.organization_id == organization_id)
        rows = q.all()
        out = []
        for r in rows:
            try:
                vec = json.loads(r.vector_json or "[]")
            except ValueError:
                vec = []
            try:
                meta = json.loads(r.metadata_json or "{}")
            except ValueError:
                meta = {}
            out.append(
                {
                    "id": r.id,
                    "organization_id": r.organization_id,
                    "vector": vec,
                    "metadata": meta,
                    "text": r.text,
                    "created_at": r.created_at,
                }
            )
        return out
    finally:
        db.close()


def clear_endee_vectors_db(organization_id: Optional[str] = None) -> int:
    db = SessionLocal()
    try:
        q = db.query(EndeeVectorDB)
        if organization_id is not None:
            q = q.filter(EndeeVectorDB.organization_id == organization_id)
        deleted = q.delete(synchronize_session=False)
        db.commit()
        return int(deleted)
    finally:
        db.close()


def search_incidents_hybrid_db(
    *,
    organization_id: str,
    query: Optional[str] = None,
    camera_id: Optional[str] = None,
    site_name: Optional[str] = None,
    event_type: Optional[str] = None,
    severity: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    limit: int = 25,
) -> List[Dict[str, Any]]:
    """Filter tenant incidents by SQL metadata, date/time bounds, and keyword terms."""
    items = get_all_events(organization_id=organization_id)
    terms = [t for t in re.split(r"\s+", (query or "").lower().strip()) if len(t) >= 2]
    results: List[Dict[str, Any]] = []

    for item in items:
        if camera_id and item.get("camera_id") != camera_id:
            continue
        if site_name and item.get("site_name", "").lower() != site_name.lower():
            continue
        if event_type and item.get("type", "").lower() != event_type.lower():
            continue
        if severity and item.get("severity", "").lower() != severity.lower():
            continue
        ts = str(item.get("timestamp") or "")
        if start_time and ts and ts < start_time:
            continue
        if end_time and ts and ts > end_time:
            continue

        score = 1.0
        if terms:
            intel = item.get("intelligence") or {}
            analysis = intel.get("analysis") or {}
            searchable = " ".join(
                [
                    str(item.get("type", "")),
                    str(item.get("camera_id", "")),
                    str(item.get("site_name", "")),
                    str(item.get("severity", "")),
                    str(item.get("resolution_notes") or ""),
                    str(analysis.get("incident_summary") or ""),
                    " ".join(analysis.get("visible_observations") or []),
                ]
            ).lower()
            hits = sum(1 for tok in terms if tok in searchable)
            if hits == 0:
                continue
            score = round(hits / len(terms), 3)

        enriched = {**item, "match_score": score}
        results.append(enriched)

    results.sort(key=lambda r: (r["match_score"], r["id"]), reverse=True)
    return results[:limit]


def get_analytics_summary_db(organization_id: str, days: int = 7) -> Dict[str, Any]:
    """Compute real SQL operational analytics and cross-facility comparisons."""
    events = get_all_events(organization_id=organization_id)
    cameras = list_cameras_db(organization_id=organization_id)
    rules = list_rules_db(organization_id=organization_id)

    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat()
    recent = [e for e in events if str(e.get("timestamp") or "") >= cutoff]

    by_severity: Dict[str, int] = {}
    by_event_type: Dict[str, int] = {}
    by_lifecycle: Dict[str, int] = {}
    by_site: Dict[str, Dict[str, Any]] = {}
    by_camera: Dict[str, int] = {}
    daily_trend: Dict[str, int] = {}

    for ev in recent:
        sev = str(ev.get("severity") or "high")
        ev_type = str(ev.get("type") or "UNKNOWN")
        life = str(ev.get("lifecycle_status") or "pending_review")
        site = str(ev.get("site_name") or "Main Facility")
        cam = str(ev.get("camera_id") or "cam-main")
        day_key = str(ev.get("timestamp") or "")[:10] or "unknown"

        by_severity[sev] = by_severity.get(sev, 0) + 1
        by_event_type[ev_type] = by_event_type.get(ev_type, 0) + 1
        by_lifecycle[life] = by_lifecycle.get(life, 0) + 1
        by_camera[cam] = by_camera.get(cam, 0) + 1
        daily_trend[day_key] = daily_trend.get(day_key, 0) + 1

        site_bucket = by_site.setdefault(
            site,
            {"site_name": site, "total_incidents": 0, "critical": 0, "resolved": 0, "false_positive": 0},
        )
        site_bucket["total_incidents"] += 1
        if sev == "critical":
            site_bucket["critical"] += 1
        if life == "resolved":
            site_bucket["resolved"] += 1
        if life == "false_positive":
            site_bucket["false_positive"] += 1

    resolved_count = by_lifecycle.get("resolved", 0)
    fp_count = by_lifecycle.get("false_positive", 0)
    return {
        "organization_id": organization_id,
        "window_days": days,
        "total_incidents": len(recent),
        "all_time_incidents": len(events),
        "active_cameras": sum(1 for c in cameras if c.get("status") == "online"),
        "total_cameras": len(cameras),
        "enabled_rules": sum(1 for r in rules if r.get("enabled")),
        "resolved_incidents": resolved_count,
        "false_positives": fp_count,
        "by_severity": by_severity,
        "by_event_type": by_event_type,
        "by_lifecycle": by_lifecycle,
        "by_camera": by_camera,
        "facility_comparison": sorted(
            by_site.values(),
            key=lambda s: s["total_incidents"],
            reverse=True,
        ),
        "daily_trend": [{"date": k, "count": daily_trend[k]} for k in sorted(daily_trend)],
    }


# ---------------------------------------------------------------------------
# Phase 4: Edge AI Gateway Registration, Heartbeats & Idempotent Cloud Sync
# ---------------------------------------------------------------------------

def upsert_edge_gateway_db(
    *,
    gateway_id: str,
    organization_id: str,
    name: str,
    site_name: str = "Main Facility",
    gateway_version: str = "1.0.0-edge",
    runtime_backend: str = "pytorch_cpu",
    hardware: Optional[Dict[str, Any]] = None,
    queue_depth: int = 0,
    cameras_count: int = 0,
    cpu_pct: float = 0.0,
    ram_pct: float = 0.0,
    gpu_name: Optional[str] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        now_iso = _utcnow_iso()
        row = (
            db.query(EdgeGatewayDB)
            .filter(
                EdgeGatewayDB.id == gateway_id,
                EdgeGatewayDB.organization_id == organization_id,
            )
            .first()
        )
        if not row:
            row = EdgeGatewayDB(
                id=gateway_id,
                organization_id=organization_id,
                site_name=site_name,
                name=name,
                gateway_version=gateway_version,
                runtime_backend=runtime_backend,
                hardware_json=json.dumps(hardware or {}),
                status="online",
                queue_depth=queue_depth,
                cameras_count=cameras_count,
                cpu_pct=cpu_pct,
                ram_pct=ram_pct,
                gpu_name=gpu_name,
                last_heartbeat_at=now_iso,
                created_at=now_iso,
            )
            db.add(row)
        else:
            row.name = name
            row.site_name = site_name
            row.gateway_version = gateway_version
            row.runtime_backend = runtime_backend
            row.hardware_json = json.dumps(hardware or {})
            row.status = "degraded" if queue_depth > 100 else "online"
            row.queue_depth = queue_depth
            row.cameras_count = cameras_count
            row.cpu_pct = cpu_pct
            row.ram_pct = ram_pct
            row.gpu_name = gpu_name
            row.last_heartbeat_at = now_iso
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "organization_id": row.organization_id,
            "site_name": row.site_name,
            "name": row.name,
            "gateway_version": row.gateway_version,
            "runtime_backend": row.runtime_backend,
            "hardware": json.loads(row.hardware_json or "{}"),
            "status": row.status,
            "queue_depth": row.queue_depth,
            "cameras_count": row.cameras_count,
            "cpu_pct": row.cpu_pct,
            "ram_pct": row.ram_pct,
            "gpu_name": row.gpu_name,
            "last_heartbeat_at": row.last_heartbeat_at,
            "created_at": row.created_at,
        }
    finally:
        db.close()


def list_edge_gateways_db(organization_id: str) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        rows = (
            db.query(EdgeGatewayDB)
            .filter(EdgeGatewayDB.organization_id == organization_id)
            .order_by(EdgeGatewayDB.last_heartbeat_at.desc())
            .all()
        )
        return [
            {
                "id": r.id,
                "organization_id": r.organization_id,
                "site_name": r.site_name,
                "name": r.name,
                "gateway_version": r.gateway_version,
                "runtime_backend": r.runtime_backend,
                "hardware": json.loads(r.hardware_json or "{}"),
                "status": r.status,
                "queue_depth": r.queue_depth,
                "cameras_count": r.cameras_count,
                "cpu_pct": r.cpu_pct,
                "ram_pct": r.ram_pct,
                "gpu_name": r.gpu_name,
                "last_heartbeat_at": r.last_heartbeat_at,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    finally:
        db.close()


def ingest_edge_event_idempotent_db(
    *,
    organization_id: str,
    idempotency_key: str,
    event_type: str,
    path: str,
    track_ids: List[Any],
    camera_id: str = "cam-edge",
    site_name: str = "Main Facility",
    severity: str = "high",
    model_version: str = "edge-yolo-1.0",
    timestamp: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert an edge event if not yet seen for this idempotency_key; return duplicate flag cleanly."""
    db = SessionLocal()
    try:
        existing = (
            db.query(EventDB)
            .filter(
                EventDB.organization_id == organization_id,
                EventDB.idempotency_key == idempotency_key,
            )
            .first()
        )
        if existing:
            return {"event_id": existing.id, "duplicate": True}

        row = EventDB(
            organization_id=organization_id,
            type=event_type,
            timestamp=timestamp or _utcnow_iso(),
            path=path,
            track_ids=json.dumps(track_ids or []),
            camera_id=camera_id,
            site_name=site_name,
            severity=severity,
            review_status="pending_review",
            lifecycle_status="pending_review",
            model_version=model_version,
            idempotency_key=idempotency_key,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {"event_id": row.id, "duplicate": False}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Phase 5: Subscription Billing, Quotas & Idempotent Webhooks
# ---------------------------------------------------------------------------

def apply_billing_event_idempotent_db(
    *,
    webhook_event_id: str,
    organization_id: str,
    provider: str,
    event_type: str,
    plan_tier: str,
    camera_quota: int,
    retention_days: int,
    amount_usd: float,
    payload: Optional[Dict[str, Any]] = None,
    actor_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        existing = (
            db.query(BillingEventDB)
            .filter(BillingEventDB.webhook_event_id == webhook_event_id)
            .first()
        )
        if existing:
            return {"duplicate": True, "billing_event_id": existing.id, "plan_tier": existing.plan_tier}

        org = db.query(OrganizationDB).filter(OrganizationDB.id == organization_id).first()
        if not org:
            raise ValueError(f"Organization '{organization_id}' not found.")

        org.plan_tier = plan_tier
        org.camera_quota = int(camera_quota)
        org.retention_days = int(retention_days)

        ev = BillingEventDB(
            webhook_event_id=webhook_event_id,
            organization_id=organization_id,
            provider=provider,
            event_type=event_type,
            plan_tier=plan_tier,
            amount_usd=float(amount_usd),
            status="completed",
            payload_json=json.dumps(payload or {}),
            created_at=_utcnow_iso(),
        )
        db.add(ev)
        db.add(
            AuditLogDB(
                organization_id=organization_id,
                actor_user_id=actor_user_id or 0,
                action="billing.plan_updated",
                resource_type="organization",
                resource_id=organization_id,
                metadata_json=json.dumps({"plan_tier": plan_tier, "camera_quota": camera_quota, "provider": provider}),
                created_at=_utcnow_iso(),
            )
        )
        db.commit()
        db.refresh(ev)
        return {
            "duplicate": False,
            "billing_event_id": ev.id,
            "organization": {
                "id": org.id,
                "plan_tier": org.plan_tier,
                "camera_quota": org.camera_quota,
                "retention_days": org.retention_days,
            },
        }
    finally:
        db.close()


def list_billing_events_db(organization_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        rows = (
            db.query(BillingEventDB)
            .filter(BillingEventDB.organization_id == organization_id)
            .order_by(BillingEventDB.id.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": r.id,
                "webhook_event_id": r.webhook_event_id,
                "provider": r.provider,
                "event_type": r.event_type,
                "plan_tier": r.plan_tier,
                "amount_usd": r.amount_usd,
                "status": r.status,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    finally:
        db.close()


def list_all_organizations_admin_db() -> List[Dict[str, Any]]:
    """Cross-tenant organization summary for platform_super_admin console."""
    db = SessionLocal()
    try:
        orgs = db.query(OrganizationDB).order_by(OrganizationDB.created_at.desc()).all()
        results: List[Dict[str, Any]] = []
        for org in orgs:
            cam_count = db.query(CameraDB).filter(CameraDB.organization_id == org.id).count()
            inc_count = db.query(EventDB).filter(EventDB.organization_id == org.id).count()
            gw_count = db.query(EdgeGatewayDB).filter(EdgeGatewayDB.organization_id == org.id).count()
            mem_count = (
                db.query(OrgMembershipDB)
                .filter(OrgMembershipDB.organization_id == org.id, OrgMembershipDB.status == "active")
                .count()
            )
            usage_rows = db.query(AiUsageLogDB).filter(AiUsageLogDB.organization_id == org.id).all()
            ai_cost = round(sum(r.estimated_cost_usd for r in usage_rows), 6)
            ai_tokens = sum(r.total_tokens for r in usage_rows)
            results.append(
                {
                    "id": org.id,
                    "name": org.name,
                    "slug": org.slug,
                    "industry": org.industry,
                    "plan_tier": org.plan_tier,
                    "camera_quota": org.camera_quota,
                    "retention_days": org.retention_days,
                    "status": org.status,
                    "created_at": org.created_at,
                    "cameras_count": cam_count,
                    "incidents_count": inc_count,
                    "gateways_count": gw_count,
                    "members_count": mem_count,
                    "ai_tokens_total": ai_tokens,
                    "ai_cost_usd": ai_cost,
                }
            )
        return results
    finally:
        db.close()


def get_platform_overview_db() -> Dict[str, Any]:
    """Cross-tenant platform health & commercial overview for platform_super_admin."""
    db = SessionLocal()
    try:
        orgs = list_all_organizations_admin_db()
        by_plan: Dict[str, int] = {}
        active_orgs = 0
        for o in orgs:
            if o["status"] == "active":
                active_orgs += 1
            by_plan[o["plan_tier"]] = by_plan.get(o["plan_tier"], 0) + 1

        total_users = db.query(UserDB).count()
        total_cameras = db.query(CameraDB).count()
        total_incidents = db.query(EventDB).count()
        total_gateways = db.query(EdgeGatewayDB).count()
        online_gateways = db.query(EdgeGatewayDB).filter(EdgeGatewayDB.status == "online").count()
        ai_rows = db.query(AiUsageLogDB).all()

        return {
            "organizations_total": len(orgs),
            "organizations_active": active_orgs,
            "organizations_by_plan": by_plan,
            "users_total": total_users,
            "cameras_total": total_cameras,
            "incidents_total": total_incidents,
            "gateways_total": total_gateways,
            "gateways_online": online_gateways,
            "ai_requests_total": len(ai_rows),
            "ai_tokens_total": sum(r.total_tokens for r in ai_rows),
            "ai_cost_usd_total": round(sum(r.estimated_cost_usd for r in ai_rows), 6),
        }
    finally:
        db.close()


def update_organization_subscription_admin_db(
    organization_id: str,
    plan_tier: str,
    camera_quota: int,
    retention_days: int,
    status: str,
    actor_user_id: int,
) -> Optional[Dict[str, Any]]:
    """Super-admin subscription/status override with immutable audit logging."""
    db = SessionLocal()
    try:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == organization_id).first()
        if not org:
            return None
        org.plan_tier = plan_tier
        org.camera_quota = int(camera_quota)
        org.retention_days = int(retention_days)
        org.status = status
        db.add(
            AuditLogDB(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action="platform_admin.subscription_updated",
                resource_type="organization",
                resource_id=organization_id,
                metadata_json=json.dumps(
                    {
                        "plan_tier": plan_tier,
                        "camera_quota": camera_quota,
                        "retention_days": retention_days,
                        "status": status,
                    }
                ),
                created_at=_utcnow_iso(),
            )
        )
        db.commit()
        db.refresh(org)
        return {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "plan_tier": org.plan_tier,
            "camera_quota": org.camera_quota,
            "retention_days": org.retention_days,
            "status": org.status,
        }
    finally:
        db.close()


def list_all_gateways_admin_db() -> List[Dict[str, Any]]:
    """Cross-tenant Edge AI Gateway status view for platform operations."""
    db = SessionLocal()
    try:
        rows = db.query(EdgeGatewayDB).order_by(EdgeGatewayDB.last_heartbeat_at.desc()).all()
        return [
            {
                "id": g.id,
                "organization_id": g.organization_id,
                "site_name": g.site_name,
                "name": g.name,
                "gateway_version": g.gateway_version,
                "runtime_backend": g.runtime_backend,
                "status": g.status,
                "queue_depth": g.queue_depth,
                "cameras_count": g.cameras_count,
                "cpu_pct": g.cpu_pct,
                "ram_pct": g.ram_pct,
                "gpu_name": g.gpu_name,
                "last_heartbeat_at": g.last_heartbeat_at,
            }
            for g in rows
        ]
    finally:
        db.close()


def record_security_event_db(
    *,
    organization_id: str = "org-default",
    event_type: str,
    severity: str = "medium",
    actor_email: Optional[str] = None,
    source_ip: Optional[str] = None,
    destination: Optional[str] = None,
    resource: Optional[str] = None,
    blocked: bool = True,
    details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist privacy-safe security telemetry without credentials or raw customer content."""
    db = SessionLocal()
    try:
        row = SecurityEventDB(
            organization_id=organization_id or DEFAULT_ORG_ID,
            event_type=event_type,
            severity=severity,
            actor_email=actor_email,
            source_ip=source_ip,
            destination=destination,
            resource=resource,
            blocked=bool(blocked),
            details_json=json.dumps(details or {}),
            created_at=_utcnow_iso(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "organization_id": row.organization_id,
            "event_type": row.event_type,
            "severity": row.severity,
            "actor_email": row.actor_email,
            "source_ip": row.source_ip,
            "destination": row.destination,
            "resource": row.resource,
            "blocked": bool(row.blocked),
            "details": details or {},
            "created_at": row.created_at,
        }
    finally:
        db.close()


def list_security_events_db(organization_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        q = db.query(SecurityEventDB)
        if organization_id:
            q = q.filter(SecurityEventDB.organization_id == organization_id)
        rows = q.order_by(SecurityEventDB.id.desc()).limit(limit).all()
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                det = json.loads(r.details_json or "{}")
            except Exception:
                det = {}
            out.append(
                {
                    "id": r.id,
                    "organization_id": r.organization_id,
                    "event_type": r.event_type,
                    "severity": r.severity,
                    "actor_email": r.actor_email,
                    "source_ip": r.source_ip,
                    "destination": r.destination,
                    "resource": r.resource,
                    "blocked": bool(r.blocked),
                    "details": det,
                    "created_at": r.created_at,
                }
            )
        return out
    finally:
        db.close()


def get_org_ai_policy_db(organization_id: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == organization_id).first()
        if not org:
            return {"ai_mode": "privacy_redacted_cloud", "ai_kill_switch": False}
        return {
            "ai_mode": org.ai_mode or "privacy_redacted_cloud",
            "ai_kill_switch": bool(org.ai_kill_switch),
        }
    finally:
        db.close()


def set_org_ai_policy_db(
    organization_id: str,
    *,
    ai_mode: Optional[str] = None,
    ai_kill_switch: Optional[bool] = None,
    actor_user_id: int = 0,
) -> Optional[Dict[str, Any]]:
    db = SessionLocal()
    try:
        org = db.query(OrganizationDB).filter(OrganizationDB.id == organization_id).first()
        if not org:
            return None
        if ai_mode is not None:
            org.ai_mode = ai_mode
        if ai_kill_switch is not None:
            org.ai_kill_switch = bool(ai_kill_switch)
        db.add(
            AuditLogDB(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action="security.ai_policy_updated",
                resource_type="organization",
                resource_id=organization_id,
                metadata_json=json.dumps({"ai_mode": org.ai_mode, "ai_kill_switch": bool(org.ai_kill_switch)}),
                created_at=_utcnow_iso(),
            )
        )
        db.commit()
        return {"organization_id": org.id, "ai_mode": org.ai_mode, "ai_kill_switch": bool(org.ai_kill_switch)}
    finally:
        db.close()


def get_security_ops_summary_db(organization_id: Optional[str] = None) -> Dict[str, Any]:
    """Compute real SQL-backed security metrics for Security Operations Dashboard."""
    db = SessionLocal()
    try:
        sec_q = db.query(SecurityEventDB)
        sess_q = db.query(SessionDB)
        audit_q = db.query(AuditLogDB)
        gw_q = db.query(EdgeGatewayDB)
        if organization_id:
            sec_q = sec_q.filter(SecurityEventDB.organization_id == organization_id)
            sess_q = sess_q.filter(SessionDB.organization_id == organization_id)
            audit_q = audit_q.filter(AuditLogDB.organization_id == organization_id)
            gw_q = gw_q.filter(EdgeGatewayDB.organization_id == organization_id)

        sec_rows = sec_q.order_by(SecurityEventDB.id.desc()).all()
        active_sessions = sess_q.filter(SessionDB.revoked.is_(False)).count()
        revoked_sessions = sess_q.filter(SessionDB.revoked.is_(True)).count()
        audit_count = audit_q.count()
        gateways = gw_q.all()

        counts_by_type: Dict[str, int] = {}
        for r in sec_rows:
            counts_by_type[r.event_type] = counts_by_type.get(r.event_type, 0) + 1

        mfa_users = db.query(UserDB).filter(UserDB.mfa_enabled.is_(True)).count()
        total_users = db.query(UserDB).count()

        return {
            "failed_logins": counts_by_type.get("login_failed", 0),
            "blocked_unauthorized_requests": counts_by_type.get("rbac_denied", 0)
            + counts_by_type.get("cross_tenant_blocked", 0),
            "cross_tenant_attempts": counts_by_type.get("cross_tenant_blocked", 0),
            "dlp_violations": counts_by_type.get("dlp_blocked", 0),
            "egress_blocked": counts_by_type.get("egress_blocked", 0),
            "blocked_external_ai_requests": counts_by_type.get("ai_blocked", 0),
            "camera_access_events": counts_by_type.get("camera_access", 0),
            "active_sessions": active_sessions,
            "revoked_sessions": revoked_sessions,
            "audit_events_total": audit_count,
            "mfa_enrolled_users": mfa_users,
            "total_users": total_users,
            "gateways_total": len(gateways),
            "gateways_online": sum(1 for g in gateways if g.status == "online"),
            "counts_by_type": counts_by_type,
        }
    finally:
        db.close()
