from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile

from backend.app.core.guardrails import validate_upload_file
from backend.app.core.session_store import session_manager
from backend.app.services.ingestion import ingest_dataset
from backend.app.core.security import get_current_user

router = APIRouter(prefix="/api/datasets", tags=["Datasets"])


def _require_own_session(x_session_id: str, current_user: dict) -> None:
    if x_session_id != current_user["session_id"]:
        raise HTTPException(status_code=403, detail="This dataset session does not belong to the authenticated user session.")


@router.post("/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    content = await file.read()
    is_safe, reason = validate_upload_file(file.filename or "", len(content))
    if not is_safe:
        raise HTTPException(status_code=400, detail=reason)
    await file.seek(0)

    dataset_meta = await ingest_dataset(file, session_id=x_session_id)
    session_manager.set_active_dataset(x_session_id, dataset_meta)

    return {
        "message": "Dataset ingested and isolated successfully.",
        "dataset_id": dataset_meta["dataset_id"],
        "filename": dataset_meta["filename"],
        "pii_columns_detected": dataset_meta["pii_columns"],
        "profile": dataset_meta["profile"],
    }


@router.get("/list")
def list_session_datasets(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    return session_manager.list_datasets(x_session_id)


@router.get("/active")
def get_active_dataset(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    active = session_manager.get_active_dataset(x_session_id)
    if not active:
        raise HTTPException(status_code=404, detail="No active dataset in this session.")
    return {
        "dataset_id": active["dataset_id"],
        "filename": active["filename"],
        "pii_columns": active["pii_columns"],
        "profile": active["profile"],
    }


@router.post("/select/{dataset_id}")
def select_active_dataset(
    dataset_id: str,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    selected = session_manager.select_dataset(x_session_id, dataset_id)
    if not selected:
        raise HTTPException(status_code=404, detail="Dataset not found in this session.")
    return {
        "dataset_id": selected["dataset_id"],
        "filename": selected["filename"],
        "pii_columns": selected["pii_columns"],
        "profile": selected["profile"],
    }


@router.delete("/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    result = session_manager.remove_dataset(x_session_id, dataset_id)
    if not result["removed"]:
        raise HTTPException(status_code=404, detail="Dataset not found in this session.")
    active = result["active_dataset"]
    return {
        "removed": True,
        "removed_dataset_id": dataset_id,
        "active_dataset": (
            {
                "dataset_id": active["dataset_id"],
                "filename": active["filename"],
                "pii_columns": active["pii_columns"],
                "profile": active["profile"],
            }
            if active
            else None
        ),
    }


@router.post("/logout")
def logout_and_clear(
    save_to_history: bool = False,
    x_session_id: str = Header(default="default_user"),
    current_user: dict = Depends(get_current_user),
):
    _require_own_session(x_session_id, current_user)
    return session_manager.logout_session(x_session_id, save_to_history=save_to_history)


@router.get("/history")
def get_session_history(x_session_id: str = Header(default="default_user"), current_user: dict = Depends(get_current_user)):
    _require_own_session(x_session_id, current_user)
    return {"history": session_manager.get_history(x_session_id)}
