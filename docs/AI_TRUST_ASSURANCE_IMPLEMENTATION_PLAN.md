# AI Trust & Assurance Implementation Plan

1. Reuse AgentTrace, LLMCallLog, graph guardrail checks, verification badges, and the existing Langfuse client.
2. Add an owner-scoped persisted assurance snapshot and create one report record for completed, blocked, or failed analysis requests.
3. Protect analysis and assurance APIs with the existing JWT/session dependency and enforce session ownership.
4. Add filtered overview, safety, evaluations, governance, report list/detail, and JSON/PDF download endpoints.
5. Add direct-refreshable protected frontend paths for Overview, AI Safety, AI Evaluations, AI Governance, and AI Reporting.
6. Keep control statuses evidence-based; report unavailable evaluation metrics as NOT_EVALUATED and never invent scores.
7. Verify database isolation, endpoint authorization, persisted trace/report correlation, file downloads, and production frontend build.
