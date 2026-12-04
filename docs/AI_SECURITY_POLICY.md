# SafeCity AI — AI & Prompt-Injection Security Policy

1. **Three Customer AI Modes (`Settings.ai_processing_mode` & `OrganizationDB.ai_mode`):**
   - `local_only`: Zero external AI API calls or model downloads. Core CV detection pipeline continues uninterrupted.
   - `privacy_redacted_cloud`: Default mode; transmits only privacy-redacted frames (`PrivacyRedactor`), DLP-scrubbed prompts, and sanitized incident identifiers.
   - `enterprise_private_inference`: Routes external requests strictly to the organization's private NIM host (`ENTERPRISE_INFERENCE_BASE_URL`).
   - *Zero-Trust Precedence:* Strictest setting (`local_only`) always overrides looser defaults (`router.py`).
2. **Prompt Injection & Agent Guardrails:**
   - All DB records, Endee snippets, and OCR/user inputs are delimited as `UNTRUSTED DATA ONLY`.
   - Controlled orchestrator tool calling ([orchestrator.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/orchestrator.py)) enforces Pydantic schemas, RBAC, emergency-service target blocklists (`911`, `police`, `fire_department`, `ems`), and explicit `human_authorized=true` checks before outbound notifications.
3. **Emergency Kill Switch:** `POST /api/security/ai-policy` (`ai_kill_switch=true`) or `AI_EXTERNAL_KILL_SWITCH=true` immediately halts all external AI calls without stopping real-time local CV processing.
