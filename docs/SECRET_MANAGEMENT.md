# SafeCity AI — Secret Management & Key Rotation Guide

1. **Managed Secrets Inventory:** `NVIDIA_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `JWT_SECRET`, `CAMERA_ENCRYPTION_KEY`, `BILLING_WEBHOOK_SECRET`, `DATABASE_URL`, SMTP/Twilio credentials, and per-camera RTSP/ONVIF passwords (`CameraDB.credentials_encrypted`).
2. **Scan Findings (2026-12-04):** Offline working-tree and full `git log --all -p` scan found **zero** real live API keys (`nvapi-`, `sk-`, `AIza`, `gsk_`) committed to Git. Live `NVIDIA_API_KEY` exists solely in untracked `.env` (excluded by `.gitignore` and `.dockerignore`).
3. **Rotation Procedures:**
   - **JWT Secret:** Deploy new `JWT_SECRET` (>= 32 random bytes); all previously issued tokens invalidate immediately and users re-authenticate cleanly.
   - **Camera Encryption Key (`CAMERA_ENCRYPTION_KEY`):** Re-encrypt stored `CameraDB.credentials_encrypted` rows using `decrypt_secret()` (old key) -> `encrypt_secret()` (new key) prior to retiring old key.
   - **API / Webhook Keys:** Rotate at NVIDIA / Stripe / Razorpay console and update secret manager env without downtime via rolling restart.
4. **Startup Guards:** `get_jwt_secret()` raises `RuntimeError` if `JWT_SECRET` is unset, `<16` chars, or default in `APP_ENV=production`.
