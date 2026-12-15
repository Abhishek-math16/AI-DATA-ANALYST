"""Explicit, operator-authorized account role reconciliation command.

Run with: python -m backend.app.admin set-role <email> <user|analyst|auditor|admin>
The operator must know and type the target email before any privilege is changed.
"""
import argparse
import getpass
import json
import logging
import uuid
from datetime import datetime, timezone

from backend.app.core.database import SessionLocal, SystemConfig, User, UserSession


def set_role(email: str, role: str) -> None:
    role = role.strip().lower()
    if role not in {"user", "analyst", "auditor", "admin"}:
        raise SystemExit("Role must be user, analyst, auditor, or admin.")
    normalized_email = email.strip().lower()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == normalized_email).first()
        if not user:
            raise SystemExit("No account matches that email.")
        print(f"Account: {user.email}\nCurrent role: {user.role}\nRequested role: {role}")
        confirmation = getpass.getpass("Type the target email to authorize this role change: ")
        if confirmation.strip().lower() != normalized_email:
            raise SystemExit("Confirmation did not match; no changes were made.")
        previous_role = user.role
        user.role = role
        actor = getpass.getuser()
        if previous_role != role:
            db.query(UserSession).filter(UserSession.user_id == user.id).update({UserSession.is_active: False})
            event_id = uuid.uuid4().hex
            db.add(SystemConfig(
                key=f"role_change_{event_id}",
                value=json.dumps({
                    "user_id": user.id,
                    "previous_role": previous_role,
                    "new_role": role,
                    "operator": actor[:64],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }, separators=(",", ":")),
            ))
        db.commit()
        if previous_role != role:
            logging.getLogger("role_admin").warning("Role changed for user_id=%s from %s to %s by local operator=%s", user.id, previous_role, role, actor)
        print("Role updated. Existing sessions were revoked; the user must sign in again.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Explicit role reconciliation for an existing account.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    role_parser = subparsers.add_parser("set-role")
    role_parser.add_argument("email")
    role_parser.add_argument("role", choices=["user", "analyst", "auditor", "admin"])
    args = parser.parse_args()
    set_role(args.email, args.role)


if __name__ == "__main__":
    main()
