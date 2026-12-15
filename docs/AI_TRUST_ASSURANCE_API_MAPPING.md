# AI Trust & Assurance API Mapping

| Route | Purpose | Access |
|---|---|---|
| GET /api/trust/overview | Persisted counts, filtered activity, assurance summaries | Authenticated owner scope |
| GET /api/trust/safety | Persisted graph guardrail outcomes with control and trace evidence | Authenticated owner scope |
| GET /api/trust/evaluations | Existing G13 result plus explicit DeepEval availability/status | Authenticated owner scope |
| GET /api/trust/governance | Evidence for verified session, isolation, policy, provider and kill-switch state | Admin/auditor |
| GET /api/trust/reports | Owner-scoped report records and filters | Authenticated owner scope |
| GET /api/trust/reports/{report_id} | Persisted redacted report detail | Owner/admin |
| GET /api/trust/reports/{report_id}/json | Download persisted evidence JSON | Owner/admin |
| GET /api/trust/reports/{report_id}/pdf | Download report generated from persisted evidence | Owner/admin |

Every analysis trace is correlated by trace ID. The new APIs do not replace existing /api/monitor, /api/export, or analysis endpoints.
