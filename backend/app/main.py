import asyncio
import os
import shutil
import time
from contextlib import asynccontextmanager
from typing import Optional
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

# Load environment variables
load_dotenv()

from app.config.settings import get_settings
from app.routes import ingest, search, ask
# Custom Imports
from app.routes.stream import router as stream_router
from app.routes.events import router as events_router
from app.routes.intelligence import router as intelligence_router
from app.routes.cameras import router as cameras_router
from app.routes.rules import router as rules_router
from app.routes.incidents import router as incidents_router
from app.routes.orgs import router as orgs_router
from app.routes.media import router as media_router
from app.routes.edge import router as edge_router
from app.routes.billing import router as billing_router
from app.routes.admin import router as admin_router
from app.routes.orchestrator import router as orchestrator_router
from app.routes.security_ops import router as security_ops_router
from app.routes.observability import metrics_registry, router as observability_router
from app.routes.stream import process_video  # Import logic for upload analysis
from app.routes.auth import router as auth_router # Import auth router
from app.routes.trtc import router as trtc_router # Import TRTC router
from app.services.camera_manager import camera_manager
from app.services.incident_queue import incident_queue
from app.services.privacy_service import purge_expired_artifacts
from app.utils.auth import AuthContext, get_auth_context, require_roles
from app.utils.database import init_db, purge_expired_intelligence_records
from app.utils.security import sanitize_video_upload
from app.utils.socket_manager import manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db()
    purge_expired_artifacts(
        events_dir=settings.events_dir,
        raw_retention_hours=settings.raw_retention_hours,
        incident_retention_days=settings.incident_retention_days,
    )
    purge_expired_intelligence_records()
    camera_manager.set_event_loop(asyncio.get_running_loop())
    await incident_queue.start()
    try:
        yield
    finally:
        camera_manager.stop_all()
        await incident_queue.stop()


# 1. Initialize App (Disable public Swagger/ReDoc in production unless explicitly enabled)
_is_prod = os.getenv("APP_ENV", os.getenv("ENV", "development")).strip().lower() == "production"
_enable_docs = (not _is_prod) or os.getenv("ENABLE_API_DOCS", "false").strip().lower() in {"1", "true", "yes"}
app = FastAPI(
    title="SafeCity AI",
    lifespan=lifespan,
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)

# 2. CORS Middleware (Explicit origins instead of wildcard + credentials)
_cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Organization-Id"],
)


@app.middleware("http")
async def _security_headers_and_limits(request, call_next):
    max_json_bytes = int(os.getenv("MAX_JSON_BODY_BYTES", str(2 * 1024 * 1024)))
    content_length = request.headers.get("content-length")
    ctype = (request.headers.get("content-type") or "").lower()
    if content_length and content_length.isdigit() and "multipart/form-data" not in ctype:
        if int(content_length) > max_json_bytes:
            return JSONResponse(status_code=413, content={"detail": "Request payload exceeds size limit."})

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; frame-ancestors 'none'; base-uri 'self'",
    )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    if _is_prod:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.middleware("http")
async def _record_prometheus_http_metrics(request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    metrics_registry.observe_request(
        request.method,
        request.url.path,
        response.status_code,
        time.perf_counter() - start,
    )
    return response

# 3. Ensure Directories Exist (events served only via authenticated /api/media/*)
os.makedirs("events", exist_ok=True)
os.makedirs("avatars", exist_ok=True)
app.mount("/avatars", StaticFiles(directory="avatars"), name="avatars")

# 5. Include Routers
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(trtc_router, prefix="/api/trtc", tags=["trtc"])
app.include_router(stream_router, prefix="/stream")
app.include_router(events_router, prefix="/api")
app.include_router(intelligence_router, prefix="/api")
app.include_router(cameras_router, prefix="/api")
app.include_router(rules_router, prefix="/api")
app.include_router(incidents_router, prefix="/api")
app.include_router(orgs_router, prefix="/api")
app.include_router(media_router, prefix="/api")
app.include_router(edge_router, prefix="/api")
app.include_router(billing_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
app.include_router(orchestrator_router, prefix="/api")
app.include_router(security_ops_router, prefix="/api")
app.include_router(observability_router)
app.include_router(ingest.router)
app.include_router(search.router)
app.include_router(ask.router)

# --- ENDPOINTS ---


@app.get("/")
def health():
    return {"status": "SafeCity AI running"}


@app.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: Optional[str] = Query(default=None),
    org_id: Optional[str] = Query(default=None),
):
    origin = websocket.headers.get("origin")
    if origin and origin.strip() not in _cors_origins:
        await websocket.close(code=1008)
        return

    auth_header = websocket.headers.get("authorization")
    bearer = (
        auth_header.replace("Bearer ", "", 1)
        if auth_header and auth_header.startswith("Bearer ")
        else None
    )
    api_key = websocket.headers.get("x-api-key") or websocket.query_params.get("api_key")
    try:
        ctx = get_auth_context(
            token=token or bearer,
            x_api_key=api_key,
            x_org_id=org_id or websocket.headers.get("x-organization-id"),
        )
    except HTTPException:
        await websocket.close(code=1008)
        return

    accepted = await manager.connect(websocket, organization_id=ctx.organization_id)
    if not accepted:
        return
    try:
        while True:
            msg = await websocket.receive_text()
            if len(msg.encode("utf-8", errors="ignore")) > 4096:
                await websocket.close(code=1009)
                break
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as e:
        manager.disconnect(websocket)
        print(f"WebSocket Error: {e}")


@app.post("/analyze-upload")
async def analyze_uploaded_video(
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(
        require_roles("org_owner", "org_admin", "safety_manager", "security_operator", "analyst")
    ),
):
    """
    Endpoint for the Frontend 'Forensic Analysis' feature.
    Saves the file securely with a UUID name inside uploads/ and runs the AI engine on it.
    """
    try:
        safe_path = sanitize_video_upload(file.filename, upload_dir="uploads")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        with open(safe_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        print(f"📂 Analyzing uploaded file: {safe_path}")
        result = await process_video(path=str(safe_path), ctx=ctx)
        return {"filename": file.filename, "organization_id": ctx.organization_id, "results": result}
    except HTTPException:
        raise
    except Exception as e:
        return {"error": str(e)}
    finally:
        if safe_path.exists():
            try:
                safe_path.unlink()
            except OSError:
                pass
