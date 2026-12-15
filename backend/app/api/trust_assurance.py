import json
import hashlib
import hmac
from datetime import date, datetime, time, timezone
from io import BytesIO
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from backend.app.core.database import AssuranceRecord, SessionLocal
from backend.app.core.security import get_current_user
from backend.app.core.observability import is_kill_switch_active
from backend.app.services.reporting import assurance_report, render_csv, render_docx, render_html, render_pdf

router = APIRouter(prefix="/api/trust", tags=["AI Trust & Assurance"])
_started_at = datetime.now(timezone.utc)


def _current_record_query(db, user: Dict[str, Any]):
    latest_id = (
        db.query(AssuranceRecord.id)
        .filter(
            AssuranceRecord.user_id == user["user_id"],
            AssuranceRecord.session_id == user.get("session_id"),
            AssuranceRecord.created_at >= _started_at,
        )
        .order_by(AssuranceRecord.created_at.desc(), AssuranceRecord.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return db.query(AssuranceRecord).filter(AssuranceRecord.id == latest_id)


def _query_records(
    user: Dict[str, Any], start_date: Optional[date], end_date: Optional[date],
    status: Optional[str], trace_id: Optional[str], dataset: Optional[str],
):
    db = SessionLocal()
    try:
        query = _current_record_query(db, user)
        if start_date:
            query = query.filter(AssuranceRecord.created_at >= datetime.combine(start_date, time.min, timezone.utc))
        if end_date:
            query = query.filter(AssuranceRecord.created_at <= datetime.combine(end_date, time.max, timezone.utc))
        if status:
            query = query.filter(AssuranceRecord.execution_status == status.lower())
        if trace_id:
            query = query.filter(AssuranceRecord.trace_id.ilike(f"%{trace_id[:64]}%"))
        if dataset:
            query = query.filter(AssuranceRecord.dataset_name.ilike(f"%{dataset[:255]}%"))
        return query.all()
    finally:
        db.close()


def _summary(row: AssuranceRecord) -> Dict[str, Any]:
    evidence = row.evidence or {}
    return {
        "report_id": row.report_id,
        "trace_id": row.trace_id,
        "timestamp": row.created_at.isoformat() if row.created_at else "",
        "dataset_name": row.dataset_name,
        "status": row.execution_status.upper(),
        "report_status": evidence.get("report", {}).get("status", "GENERATED"),
        "integrity_sha256": row.integrity_sha256,
    }


@router.get("/overview")
def overview(
    start_date: Optional[date] = None, end_date: Optional[date] = None,
    status: Optional[str] = None, trace_id: Optional[str] = None,
    dataset: Optional[str] = None, current_user: dict = Depends(get_current_user),
):
    rows = _query_records(current_user, start_date, end_date, status, trace_id, dataset)
    all_controls = [control for row in rows for control in row.evidence.get("safety", {}).get("controls", [])]
    all_metrics = [metric for row in rows for metric in row.evidence.get("evaluations", {}).get("metrics", [])]
    governance = [control for row in rows for control in row.evidence.get("governance", {}).get("controls", [])]
    executed_safety = [item for item in all_controls if item["status"] not in {"NOT_EVALUATED", "NOT_APPLICABLE"}]
    executed_metrics = [item for item in all_metrics if item["status"] not in {"NOT_EVALUATED", "NOT_APPLICABLE"}]
    evaluated_governance = [item for item in governance if item["status"] not in {"NOT_EVALUATED", "NOT_APPLICABLE"}]
    return {
        "summary": {
            "analysis_requests": len(rows),
            "safety_checks": len(executed_safety),
            "safety_failures": sum(1 for item in all_controls if item["status"] in {"FAILED", "BLOCKED", "ERROR"}),
            "blocked_requests": sum(1 for row in rows if row.execution_status == "blocked"),
            "evaluation_records": len(executed_metrics),
            "evaluation_failures": sum(1 for item in all_metrics if item["status"] in {"FAILED", "ERROR"}),
            "governance_controls": len(evaluated_governance),
            "reports_generated": sum(1 for row in rows if row.evidence.get("report", {}).get("status") == "GENERATED"),
            "report_errors": sum(1 for row in rows if row.evidence.get("report", {}).get("status") == "ERROR"),
            "evaluator_executions": sum(1 for row in rows if row.evidence.get("evaluations", {}).get("evaluator_status") == "COMPLETED"),
            "assurance_status": "REVIEW_REQUIRED" if any(item["status"] in {"FAILED", "BLOCKED", "ERROR", "WARNING"} for item in all_controls) else "NO_EVIDENCE" if not rows else "EVIDENCE_RECORDED",
        },
        "latest_activity": [_summary(row) for row in rows[:25]],
        "filters": {"start_date": start_date, "end_date": end_date, "status": status, "trace_id": trace_id, "dataset": dataset},
    }


@router.get("/safety")
def safety(
    start_date: Optional[date] = None, end_date: Optional[date] = None,
    status: Optional[str] = None, trace_id: Optional[str] = None,
    dataset: Optional[str] = None, control: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    records = _query_records(current_user, start_date, end_date, None, trace_id, dataset)
    rows = []
    for record in records:
        for item in record.evidence.get("safety", {}).get("controls", []):
            if status and item["status"].lower() != status.lower():
                continue
            if control and control.lower() not in (item.get("guardrail_id", "") + " " + item.get("name", "")).lower():
                continue
            rows.append({**item, "trace_id": record.trace_id, "timestamp": record.created_at.isoformat() if record.created_at else "", "dataset_name": record.dataset_name, "execution_status": record.execution_status.upper()})
    return {"controls": rows}


@router.get("/evaluations")
def evaluations(
    start_date: Optional[date] = None, end_date: Optional[date] = None,
    status: Optional[str] = None, trace_id: Optional[str] = None,
    dataset: Optional[str] = None, metric: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    records = _query_records(current_user, start_date, end_date, None, trace_id, dataset)
    rows = []
    for record in records:
        evaluation = record.evidence.get("evaluations", {})
        for item in evaluation.get("metrics", []):
            if status and item["status"].lower() != status.lower():
                continue
            if metric and metric.lower() not in item.get("name", "").lower():
                continue
            rows.append({**item, "trace_id": record.trace_id, "timestamp": record.created_at.isoformat() if record.created_at else "", "dataset_name": record.dataset_name, "evaluator_status": evaluation.get("evaluator_status", "NOT_EVALUATED"), "evaluator_reason": evaluation.get("evaluator_reason")})
    return {"evaluations": rows}


@router.get("/governance")
def governance(
    start_date: Optional[date] = None, end_date: Optional[date] = None,
    status: Optional[str] = None, trace_id: Optional[str] = None,
    dataset: Optional[str] = None, current_user: dict = Depends(get_current_user),
):
    records = _query_records(current_user, start_date, end_date, None, trace_id, dataset)
    controls = []
    for record in records:
        for item in record.evidence.get("governance", {}).get("controls", []):
            if status and item["status"].lower() != status.lower():
                continue
            controls.append({**item, "trace_id": record.trace_id, "timestamp": record.created_at.isoformat() if record.created_at else "", "dataset_name": record.dataset_name})
    return {
        "policy_version": "trust-assurance-v1",
        "kill_switch_active": is_kill_switch_active(),
        "controls": controls,
        "activity": [_summary(row) for row in records[:100]],
    }


@router.get("/reports")
def reports(
    start_date: Optional[date] = None, end_date: Optional[date] = None,
    status: Optional[str] = None, trace_id: Optional[str] = None,
    dataset: Optional[str] = None, current_user: dict = Depends(get_current_user),
):
    return {"reports": [_summary(row) for row in _query_records(current_user, start_date, end_date, status, trace_id, dataset)]}


def _get_owned_record(report_id: str, current_user: dict) -> AssuranceRecord:
    db = SessionLocal()
    try:
        record = _current_record_query(db, current_user).filter(AssuranceRecord.report_id == report_id).first()
        if not record:
            raise HTTPException(status_code=404, detail="Assurance report not found.")
        canonical = json.dumps(record.evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(digest, record.integrity_sha256):
            raise HTTPException(status_code=409, detail="Assurance report integrity verification failed.")
        return record
    finally:
        db.close()


@router.get("/reports/{report_id}")
def report_detail(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    return {**record.evidence, "integrity_sha256": record.integrity_sha256}


@router.get("/reports/{report_id}/json")
def download_json(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    data = {**record.evidence, "integrity_sha256": record.integrity_sha256}
    content = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    return StreamingResponse(BytesIO(content), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="assurance-{record.report_id}.json"'})


@router.get("/reports/{report_id}/pdf")
def download_pdf(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    report = assurance_report({**record.evidence, "integrity_sha256": record.integrity_sha256}, record.report_id, record.created_at, record.dataset_name)
    return StreamingResponse(BytesIO(render_pdf(report)), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="assurance-{record.report_id}.pdf"'})


@router.get("/reports/{report_id}/docx")
def download_docx(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    report = assurance_report({**record.evidence, "integrity_sha256": record.integrity_sha256}, record.report_id, record.created_at, record.dataset_name)
    return StreamingResponse(BytesIO(render_docx(report)), media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={"Content-Disposition": f'attachment; filename="assurance-{record.report_id}.docx"'})


@router.get("/reports/{report_id}/csv")
def download_csv(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    report = assurance_report({**record.evidence, "integrity_sha256": record.integrity_sha256}, record.report_id, record.created_at, record.dataset_name)
    return StreamingResponse(BytesIO(render_csv(report)), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="assurance-{record.report_id}.csv"'})


@router.get("/reports/{report_id}/html")
def download_html(report_id: str, current_user: dict = Depends(get_current_user)):
    record = _get_owned_record(report_id, current_user)
    report = assurance_report({**record.evidence, "integrity_sha256": record.integrity_sha256}, record.report_id, record.created_at, record.dataset_name)
    return StreamingResponse(BytesIO(render_html(report)), media_type="text/html; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="assurance-{record.report_id}.html"'})
