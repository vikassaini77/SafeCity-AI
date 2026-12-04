# SafeCity AI — Secure Deployment & Infrastructure Hardening

1. **Docker & Image Hygiene (`.dockerignore` & Dockerfiles):**
   - Root [.dockerignore](file:///c:/Users/hp/Desktop/SafeCity-AI/.dockerignore) blocks `.env*`, `*.db`, `events/`, `uploads/`, `avatars/`, `tests/`, `.git/`, and `node_modules/` from entering image layers.
   - [backend/Dockerfile](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/Dockerfile) executes Uvicorn under non-root UID `1000` (`USER user`).
   - [frontend/vite.config.ts](file:///c:/Users/hp/Desktop/SafeCity-AI/frontend/vite.config.ts) enforces `build.sourcemap: false` (`0` `.map` files verified in `frontend/dist/`).
2. **Production Transport & Reverse Proxy Requirements:**
   - Terminate TLS 1.2+/HTTPS and `wss://` at nginx/Cloud Load Balancer ahead of backend/frontend.
   - Keep PostgreSQL (`5432`), Redis (`6379`), Prometheus `/metrics`, and Edge Gateway LAN streams off public internet exposure.
3. **Production Environment Checklist (`APP_ENV=production`):**
   - Set strong `JWT_SECRET` (>= 32 chars) and separate `CAMERA_ENCRYPTION_KEY`.
   - Keep `ENABLE_API_DOCS=false` so `/docs`, `/redoc`, and `/openapi.json` remain disabled in production.
   - Set `COOKIE_AUTH_ENABLED=true` for HttpOnly `Secure` `SameSite=lax` browser cookies alongside short-lived tokens.
   - Configure `DETECTOR_BACKEND=onnx` with commercial non-AGPL ONNX weights and dedicated NIM (`ENTERPRISE_INFERENCE_BASE_URL`).
4. **Live Container Verification Status:** **NOT TESTED** (`docker`, `psql`, `redis-server` not installed on this workstation).
