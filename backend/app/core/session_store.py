import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.app.core.database import SessionHistory, SessionLocal


class SessionManager:
    def __init__(self):
        # Maps session_id -> {"active_dataset_id": str | None, "datasets": {dataset_id: {...}}}
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _get_or_create_session(self, session_id: str) -> Dict[str, Any]:
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                "active_dataset_id": None,
                "datasets": {},
            }
        return self._sessions[session_id]

    def set_active_dataset(self, session_id: str, dataset_meta: Dict[str, Any]) -> Dict[str, Any]:
        """Adds an uploaded dataset to the session with isolated state and makes it active."""
        sess = self._get_or_create_session(session_id)
        ds_id = dataset_meta["dataset_id"]

        entry = {
            "dataset_id": ds_id,
            "content_hash": dataset_meta.get("content_hash"),
            "filename": dataset_meta["filename"],
            "parquet_path": dataset_meta["parquet_path"],
            "profile": dataset_meta["profile"],
            "pii_columns": dataset_meta.get("pii_columns", []),
            "upload_guardrail_checks": dataset_meta.get("upload_guardrail_checks", {}),
            "formula_cells_sanitized": dataset_meta.get("formula_cells_sanitized", 0),
            "active_filters": {},
            "conversation_history": [],
            "last_sql": "",
            "last_narrative": None,
            "loaded_at": datetime.now(timezone.utc).isoformat(),
        }
        sess["datasets"][ds_id] = entry
        sess["active_dataset_id"] = ds_id
        return entry

    def get_active_dataset(self, session_id: str) -> Optional[Dict[str, Any]]:
        sess = self._sessions.get(session_id)
        if not sess or not sess.get("active_dataset_id"):
            return None
        return sess["datasets"].get(sess["active_dataset_id"])

    def list_datasets(self, session_id: str) -> Dict[str, Any]:
        sess = self._sessions.get(session_id)
        if not sess:
            return {"active_dataset_id": None, "datasets": []}

        active_id = sess.get("active_dataset_id")
        items = [
            {
                "dataset_id": ds["dataset_id"],
                "filename": ds["filename"],
                "pii_columns": ds.get("pii_columns", []),
                "profile": ds["profile"],
                "loaded_at": ds.get("loaded_at"),
                "is_active": ds["dataset_id"] == active_id,
            }
            for ds in sess["datasets"].values()
        ]
        # Most recently uploaded first
        items.sort(key=lambda x: x.get("loaded_at") or "", reverse=True)
        return {"active_dataset_id": active_id, "datasets": items}

    def select_dataset(self, session_id: str, dataset_id: str) -> Optional[Dict[str, Any]]:
        sess = self._sessions.get(session_id)
        if not sess or dataset_id not in sess["datasets"]:
            return None
        sess["active_dataset_id"] = dataset_id
        return sess["datasets"][dataset_id]

    def remove_dataset(self, session_id: str, dataset_id: str) -> Dict[str, Any]:
        """Removes one dataset from RAM and deletes its isolated Parquet file from disk."""
        sess = self._sessions.get(session_id)
        if not sess or dataset_id not in sess["datasets"]:
            return {"removed": False, "active_dataset": None}

        removed = sess["datasets"].pop(dataset_id)
        parquet_file = Path(removed["parquet_path"])
        if parquet_file.exists():
            try:
                parquet_file.unlink()
            except OSError:
                pass

        # If the removed dataset was active, fall back to the most recent remaining dataset (or None)
        if sess.get("active_dataset_id") == dataset_id:
            remaining = list(sess["datasets"].values())
            if remaining:
                remaining.sort(key=lambda x: x.get("loaded_at") or "", reverse=True)
                sess["active_dataset_id"] = remaining[0]["dataset_id"]
            else:
                sess["active_dataset_id"] = None

        return {
            "removed": True,
            "removed_dataset_id": dataset_id,
            "active_dataset": self.get_active_dataset(session_id),
        }

    def logout_session(self, session_id: str, save_to_history: bool = False) -> Dict[str, Any]:
        """Purges all datasets in the session from RAM and disk; archives summaries if opted in."""
        sess = self._sessions.pop(session_id, None)
        if not sess or not sess["datasets"]:
            return {"status": "no_active_session"}

        datasets_list = list(sess["datasets"].values())

        # Remove the entire session Parquet folder from disk
        first_path = Path(datasets_list[0]["parquet_path"]).parent
        if first_path.exists():
            shutil.rmtree(first_path, ignore_errors=True)

        if save_to_history:
            db = SessionLocal()
            try:
                for ds in datasets_list:
                    summary_text = (ds.get("last_narrative") or {}).get("executive_summary")
                    record = SessionHistory(
                        session_id=session_id,
                        dataset_id=ds["dataset_id"],
                        filename=ds["filename"],
                        summary_profile=ds["profile"]["summary"],
                        executive_summary=summary_text,
                    )
                    db.add(record)
                db.commit()
            finally:
                db.close()
            return {"status": "logged_out_and_archived", "archived_count": len(datasets_list)}

        return {"status": "logged_out_and_wiped"}

    def get_history(self, session_id: str) -> List[Dict[str, Any]]:
        db = SessionLocal()
        try:
            parts = (session_id or "").split("_")
            query = db.query(SessionHistory)
            if len(parts) >= 3 and parts[0] == "sess":
                query = query.filter(SessionHistory.session_id.like(f"sess_{parts[1]}_%"))
            else:
                query = query.filter(SessionHistory.session_id == session_id)

            records = query.order_by(SessionHistory.archived_at.desc()).limit(25).all()
            return [
                {
                    "dataset_id": r.dataset_id,
                    "filename": r.filename,
                    "summary_profile": r.summary_profile,
                    "executive_summary": r.executive_summary,
                    "created_at": r.archived_at.isoformat() if r.archived_at else None,
                }
                for r in records
            ]
        finally:
            db.close()


session_manager = SessionManager()
