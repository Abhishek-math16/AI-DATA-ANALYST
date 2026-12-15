# Project comparison

Inspected the target `agents` and source `agentic-business-analyst` directories on 2026-12-09. Both are Python FastAPI backends and React 19 + TypeScript + Vite frontends. The projects share much of the analytics implementation, but the target has a larger agent analysis workspace and the source carries additional account UI and account APIs.

| Area | Target (`agents`) | Source (`agentic-business-analyst`) | Merge decision |
|---|---|---|---|
| Frontend | `frontend/src/App.tsx` (2,800+ lines), `frontend/src/api.ts`; component-driven state, no router | `frontend/src/App.tsx` (1,400+ lines); includes primary sidebar, landing page and account profile modal | Keep target AI workspace. Adapt source profile capability and implement a target navigation rail. |
| Backend | FastAPI app in `backend/app/main.py`; routers for auth, datasets, analysis, export and monitor | Same framework and router layout; auth API includes profile/password/delete endpoints | Keep target APIs and extend target auth router with the source account endpoints. |
| Authentication | Argon2 password hashing, TOTP enrollment/login, recovery codes, bearer sessions, logout-all; registration/login are real API calls | Same MFA model; adds name change, password change and account deletion | Preserve target MFA. Use existing users/sessions and add only missing account endpoints. |
| Persistence | SQLAlchemy models for users, sessions, analysis history, agent traces and LLM calls; `init_db()` creates tables | Same model family and SQLite history file; no separate migration framework was found | No schema/table duplication; account actions reuse current tables. |
| Agent / analytics | `agents/graph.py`, `agents/analytics_engine.py`, specialist and dashboard nodes; SQL runner, ingestion, analysis, dataset and export APIs | Similar agent/backend foundation and existing UI for dashboard and dataset exploration | Target remains analytics source of truth. Do not replace its implementations. |
| BI / charts | Interactive BI dashboard code in target `App.tsx`; Plotly dependencies and API-backed dashboard filters | `DashboardPage.tsx`, `PlotChart.tsx`, Plotly; source has additional dashboard presentation code | Target already owns the dashboard; source widgets are not copied to avoid duplicate flows. |
| Data management | Upload, list, select, delete, archive/history and export flows in target components/API | `DatasetExplorer.tsx` presents the same category of capability | Retain target data workflows. |
| AI observability / guardrails | `backend/app/core/observability.py`, `guardrails.py`; `/api/monitor` and an AI monitor modal | Same backend module family and monitor modal | Keep target implementation and expose its existing monitor in navigation. |
| Landing / sign-in | Target has an in-app landing page and `LoginPage.tsx`, with real register/login/MFA API calls | Dedicated `LandingPage.tsx` and `LoginPage.tsx`; target landing/login are retained | Keep target authentication flow; source password-reset endpoints were not found. |
| Styling / components | Tailwind v4 through Vite, lucide-react, inline utility-based layouts | Tailwind v4, lucide-react and additional custom component styles | Reuse source `ProfileModal`; keep dependency versions already in target. |
| Deployment | Root Docker Compose, `.env.example`; Vite frontend and FastAPI backend | Similar Compose and env files | Preserve target configuration; environment values were not copied. |
| Tests | No tracked test suite found during bounded source inventory | No tracked test suite found | Build and compile checks can cover changed paths; backend behavior still needs runtime verification. |

## Inspection notes

- Both frontend package manifests use React 19, TypeScript 6, Vite 8, Tailwind 4, Axios, lucide-react and Plotly. No additional frontend package is needed for this merge.
- Both backend dependency manifests are `backend/requirements.txt`; the target keeps its own environment and configuration.
- The UI uses local component state rather than URL routes. Navigation therefore maps to actions and state transitions, not new route paths.
- `forgot password` and `password reset` were requested in the supplied prompt but no working API or UI implementation was found in either project. They are not represented as working functionality.
- No Git executable was available in the command environment, so repository status/diff inspection could not be used.
