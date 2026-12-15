# Integration plan

## Decisions

1. Keep `agents` as the only runnable product and retain its FastAPI, agent, ingestion, analysis, dashboard, monitoring and export implementations.
2. Treat `agentic-business-analyst` as a read-only reference. Its auth backend already uses the same target models and security helpers, so port only missing profile operations rather than copying its backend wholesale.
3. Reuse the source profile modal and attach it to target account state. Keep the target login and MFA screens because those use the target's live auth API.
4. Add a primary navigation rail that links only to target functionality. Keep the history and dataset panels as supporting workspace panels.
5. Store collapsed navigation preference locally. On narrow screens, show a drawer with a scrim and use the header hamburger to open it.
6. Do not add fake Forgot Password, reset-password, admin, saved-analysis or data-source pages. No verified implementations exist for these features.

## Work sequence

1. Inspect both project manifests, entry points, API routers, models, UI modules and deployment files.
2. Add account profile/password/delete request schemas and routes using existing SQLAlchemy entities.
3. Add typed frontend API functions and reuse `ProfileModal` for profile/security tasks.
4. Add navigation actions for AI Analyst, the generated BI dashboard, datasets, observability, profile and sign-out.
5. Write comparison, feature matrix, route map and status documents.
6. Run frontend production build and Python syntax checks for changed backend modules. If dependencies or runtime services are missing, record that limitation rather than changing project-wide versions.

## Data and security notes

- Account deletion requires password confirmation and removes session history and observability records associated with the user's sessions before deleting the user.
- Password changes require the current password, reject reuse of the current password and revoke the user's other active sessions.
- The current session stays active after password change.
- Navigation visibility is a convenience only. API authorization remains the security boundary; existing route-level role enforcement was not comprehensively tested.
- The project uses `Base.metadata.create_all`; no migration history was discovered, and no schema changes are needed for these account operations.

## Remaining product work

- Password reset requires an email or other trusted delivery channel and reset-token lifecycle. Neither app includes this service, so it needs a separately designed implementation.
- Preferences and full theme support need a target-wide design-token pass to avoid mixed themes.
- Test role-specific API access and account deletion against a disposable database before production use.
