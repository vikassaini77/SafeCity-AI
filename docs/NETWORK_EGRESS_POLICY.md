# SafeCity AI — Network Egress Policy & Approved Destination Inventory

Implemented in [egress.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/egress.py).

## Approved External Destinations (`DEFAULT_ALLOWED_EGRESS_HOSTS`)
| Destination Host | Protocol | Data Sent | Policy Conditions |
| :--- | :--- | :--- | :--- |
| `integrate.api.nvidia.com` (or tenant `ENTERPRISE_INFERENCE_BASE_URL`) | HTTPS | Privacy-redacted incident frames (`PrivacyRedactor`), DLP-scrubbed prompts | Blocked in `local_only` mode, when `ai_kill_switch=true`, or `EXTERNAL_VLM_AUTHORIZED=false` |
| `api.openai.com` / `generativelanguage.googleapis.com` | HTTPS | Same as above | Inactive unless explicitly authorized (`ALLOW_PROVIDER_FALLBACK=true` AND `FALLBACK_AUTHORIZED=true`) |
| `hooks.slack.com` / `api.twilio.com` / `api.telegram.org` / `graph.facebook.com` | HTTPS | DLP-sanitized alert metadata (event type, severity, camera ID) | Disabled unless `NOTIFICATIONS_LIVE_SEND=true`; DLP blocks credentials & secret fields |

- Unlisted domains, `http://` (except explicit local enterprise inference), `169.254.169.254`, and multicast/loopback targets raise `EgressBlockedError` and log `egress_blocked` to `security_events`.
- `EMBEDDING_ALLOW_DOWNLOAD=false` prevents automatic outbound HuggingFace Hub downloads on cold start.
- Infrastructure recommendation: mirror this allowlist via cloud Security Groups / egress firewall in production.
