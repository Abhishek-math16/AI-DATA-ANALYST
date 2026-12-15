# Role assignment and reconciliation

New registrations are created with the normal `user` role. Registration rejects client-supplied fields such as `role` and `is_admin`. Administrative access is checked against the database on each authenticated request; the role claim in an older JWT is not authoritative.

## Existing account review

At implementation time the configured database contained one account with the `admin` role and no other user roles. The prior registration code promoted the first account automatically, so that role may have originated from registration. The account's authorization cannot be established from application data alone. It was preserved to avoid removing access from a potentially authorized administrator. An operator who verifies the account owner should decide whether it remains admin or is changed to the normal user role.

## Controlled correction

Run the command from the repository root with an operator account that has database access:

```powershell
.\.venv\Scripts\python.exe -m backend.app.admin set-role <verified-email> user
```

Use `admin` instead of `user` only after confirming the recipient is authorized. The command prints the current and requested role, requires the operator to type the exact target email, revokes that account's active sessions after a role change, and records a local operator log entry. No registration or profile API can assign roles.
