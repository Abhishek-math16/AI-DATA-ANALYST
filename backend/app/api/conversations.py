from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, and_

from backend.app.core.database import Conversation, SessionLocal
from backend.app.core.security import get_current_user

router = APIRouter(prefix="/api/conversations", tags=["Conversation History"])


class ConversationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    status: str = Field(default="Completed", max_length=32)
    response: dict


class ConversationUpdate(BaseModel):
    response: dict


def _to_dict(row: Conversation) -> dict:
    response = {key: value for key, value in row.response.items() if key != "_dataset_content_hash"}
    timestamp = row.created_at
    if row.thread_id and timestamp and timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return {
        "id": row.id,
        "thread_id": row.thread_id or row.id,
        "question": row.response.get("question") or row.title,
        "status": row.status,
        "timestamp": timestamp.isoformat() if timestamp else None,
        "response": response,
    }


def _thread_filter(thread_id: str):
    return or_(Conversation.thread_id == thread_id, and_(Conversation.thread_id.is_(None), Conversation.id == thread_id))


def load_thread_context(user_id: int, thread_id: str, dataset_id: str, content_hash: str | None = None) -> list[dict]:
    same_dataset = Conversation.response["dataset_id"].as_string() == dataset_id
    if content_hash:
        same_dataset = or_(same_dataset, Conversation.response["_dataset_content_hash"].as_string() == content_hash)
    with SessionLocal() as db:
        rows = (
            db.query(Conversation).filter(
                Conversation.user_id == user_id,
                _thread_filter(thread_id),
                same_dataset,
                Conversation.status.in_(("Completed", "Needs your input")),
            )
            .order_by(Conversation.created_at.desc(), Conversation.id.desc())
            .limit(6)
            .all()
        )
        return [row.response for row in reversed(rows)]


def save_thread_turn(user_id: int, thread_id: str, response: dict, content_hash: str | None) -> str:
    status = "Completed"
    if response.get("guardrail_blocked"):
        status = "Blocked"
    elif response.get("response_refused"):
        status = "Model refused"
    elif (response.get("verification_badges") or {}).get("sql_valid") is False:
        status = "Needs your input"

    with SessionLocal() as db:
        turn_id = str(uuid4())
        db.add(Conversation(
            id=turn_id, user_id=user_id, thread_id=thread_id,
            title=(response.get("question") or "Analysis")[:500], status=status,
            response={**response, "_dataset_content_hash": content_hash},
        ))
        db.commit()
        return turn_id


@router.get("")
def list_conversations(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        thread_key = func.coalesce(Conversation.thread_id, Conversation.id)
        recent_threads = (
            db.query(thread_key).filter(Conversation.user_id == current_user["user_id"])
            .group_by(thread_key).order_by(func.max(Conversation.created_at).desc()).limit(200)
        )
        rows = (
            db.query(Conversation)
            .filter(Conversation.user_id == current_user["user_id"], thread_key.in_(recent_threads.statement))
            .order_by(Conversation.created_at.desc(), Conversation.id.desc())
            .all()
        )
        return {"conversations": [_to_dict(row) for row in rows]}
    finally:
        db.close()


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: UUID, current_user: dict = Depends(get_current_user)):
    with SessionLocal() as db:
        deleted = db.query(Conversation).filter(
            Conversation.user_id == current_user["user_id"], _thread_filter(str(thread_id)),
        ).delete(synchronize_session=False)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        db.commit()
        return {"deleted": deleted}


@router.post("", status_code=201)
def create_conversation(payload: ConversationCreate, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = Conversation(
            id=str(uuid4()),
            user_id=current_user["user_id"],
            title=payload.title.strip(),
            status=payload.status,
            response=payload.response,
            created_at=datetime.now().astimezone(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("")
def clear_conversations(current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        deleted = (
            db.query(Conversation)
            .filter(Conversation.user_id == current_user["user_id"])
            .delete(synchronize_session=False)
        )
        db.commit()
        return {"deleted": deleted}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/{conversation_id}")
def update_conversation(conversation_id: str, payload: ConversationUpdate, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = db.query(Conversation).filter(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user["user_id"],
        ).first()
        if not row:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if row.thread_id:
            updates = {key: payload.response[key] for key in ("dashboard", "kpis") if key in payload.response}
            row.response = {**row.response, **updates}
        else:
            row.response = payload.response
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("/{conversation_id}")
def delete_conversation(conversation_id: str, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = (
            db.query(Conversation)
            .filter(
                Conversation.id == conversation_id,
                Conversation.user_id == current_user["user_id"],
            )
            .first()
        )
        if not row:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        db.delete(row)
        db.commit()
        return {"deleted": conversation_id}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
