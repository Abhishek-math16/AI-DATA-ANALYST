# Route and navigation mapping

The application does not use a client-side router. The primary navigation changes existing React state or opens existing UI. Backend routes below are the actual FastAPI endpoints; the frontend paths are UI labels/actions, not URL routes.

| Navigation category / label | Target action / implementation | Backend route(s) | Availability |
|---|---|---|---|
| Workspace / AI Analyst | Closes BI Studio and returns to analysis workspace | `POST /api/analysis/ask` | Always available after authentication |
| Workspace / Analysis history | Expands existing chat history panel; selects saved runs | `GET /api/datasets/history` | History is data dependent |
| Business Intelligence / BI Dashboard | Opens the generated dashboard; requests dashboard generation when a dataset is uploaded but has no dashboard; opens the dataset upload panel when no dataset is selected | `POST /api/analysis/ask`; `POST /api/analysis/dashboard/filter` | One navigation entry; available before upload |
| Data Management / Datasets | Opens the existing right data panel | `POST /api/datasets/upload`; `GET /api/datasets/list`; dataset select/delete routes | Available after authentication |
| Platform / AI observability | Opens `AIMonitorModal` | `GET /api/monitor/overview`; `POST /api/monitor/kill-switch` | Single navigation entry; duplicate header action removed |
| Account / Profile & security | Opens the styled `ProfileModal` | `GET/PATCH /api/auth/me`; `POST /api/auth/me/change-password`; `DELETE /api/auth/me` | Single primary-navigation entry |
| Account / Sign out | Runs current session logout and local account switching | Existing dataset logout route; `POST /api/auth/logout-all` for all sessions | Available to authenticated user |

## Authentication routes

- `POST /api/auth/register`
- `POST /api/auth/login`
- `POST /api/auth/mfa/verify-setup`
- `POST /api/auth/mfa/login`
- `GET /api/auth/me`
- `PATCH /api/auth/me`
- `POST /api/auth/me/change-password`
- `DELETE /api/auth/me`
- `POST /api/auth/logout-all`

No verified forgot-password or password-reset route exists. No role-specific UI entries are shown as implemented features. Backend role checks remain authoritative and need separate endpoint-by-endpoint verification.
## AI Trust & Assurance

The authenticated frontend paths `/trust/overview`, `/trust/safety`, `/trust/evaluations`, `/trust/governance`, and `/trust/reporting` share the existing workspace theme and sidebar design. Assurance pages consume owner-scoped records from `/api/trust/*`; governance administration is restricted to persisted admin/auditor roles.

