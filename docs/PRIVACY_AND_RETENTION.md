# SafeCity AI — Privacy, Data Protection & Retention Policy

## 1. Technical Privacy Controls
- **On-Frame Redaction (`PrivacyRedactor`):** Frontal/profile Haar face cascades + upper-28% person bounding-box Gaussian blur + license plate cascade + EXIF stripping via JPEG re-encode before storage or external VLM calls.
- **No Biometric Identification:** Facial recognition, biometric identity embeddings, and emotion scoring are explicitly excluded across all CV plugins and RAG prompts.
- **Non-Repurposing Feedback Rule:** Operator review tags (`confirmed` / `false_positive`) are exported via `/api/incidents/feedback/dataset` for offline review only; unverified feedback never triggers automated model retraining or weight swaps.
- **Configurable Retention & Purge:** Startup and maintenance hooks invoke `purge_expired_artifacts()` (`RAW_RETENTION_HOURS=168` default) and `purge_expired_intelligence_records()` (`INCIDENT_RETENTION_DAYS=90` default).

## 2. Regulatory Alignment & Legal Gaps (No Unverified Certification Claim)
- Technical controls align with core principles of India's **Digital Personal Data Protection (DPDP) Act** (purpose limitation, minimization via redaction, retention bounds, breach audit logging) and **GDPR** data minimization / right-to-erasure deletion hooks.
- **Unresolved Formal Governance Requirements:** SafeCity AI does **NOT** hold ISO 27001, SOC 2 Type II, or formal GDPR/DPDP legal certification. Signing customer DPAs requires independent third-party penetration testing, appointed DPO/privacy counsel review, and transitioning off NVIDIA API Trial Terms (`integrate.api.nvidia.com`) onto a zero-retention / contracted private NIM agreement.
