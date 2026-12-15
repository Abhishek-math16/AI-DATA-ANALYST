import os
from collections import defaultdict
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.app.core.database import AgentTrace, LLMCallLog, SessionLocal, User, UserSession
from backend.app.core.security import get_current_user
from backend.app.core.observability import (
    is_kill_switch_active,
    is_langfuse_enabled,
    set_kill_switch,
)

router = APIRouter(prefix="/api/monitor", tags=["AI Monitor & Observability"])


class KillSwitchPayload(BaseModel):
    enabled: bool


@router.get("/overview")
def get_monitor_overview(limit: int = 50, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        persisted_user = db.query(User).filter(User.id == current_user["user_id"]).first()
        is_admin = bool(persisted_user and persisted_user.role in {"admin", "auditor"})
        query = db.query(AgentTrace)
        if not is_admin:
            own_sessions = [row.session_id for row in db.query(UserSession.session_id).filter(UserSession.user_id == current_user["user_id"]).all()]
            query = query.filter(AgentTrace.session_id.in_(own_sessions)) if own_sessions else query.filter(AgentTrace.session_id == current_user["session_id"])
        traces = (
            query
            .order_by(AgentTrace.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        trace_ids = [t.trace_id for t in traces]
        all_calls = (
            db.query(LLMCallLog)
            .filter(LLMCallLog.trace_id.in_(trace_ids))
            .order_by(LLMCallLog.id.asc())
            .all()
            if trace_ids
            else []
        )

        calls_by_trace = defaultdict(list)
        provider_breakdown = defaultdict(lambda: {"calls": 0, "tokens": 0, "cost_usd": 0.0, "errors": 0})
        call_type_breakdown = defaultdict(lambda: {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})

        for c in all_calls:
            calls_by_trace[c.trace_id].append({
                "id": c.id,
                "call_name": c.call_name,
                "provider": c.provider,
                "model_name": c.model_name,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "total_tokens": c.total_tokens,
                "cost_usd": round(c.cost_usd, 6),
                "latency_ms": c.latency_ms,
                "status": c.status,
                "error_message": c.error_message,
            })
            pb = provider_breakdown[f"{c.provider} ({c.model_name})"]
            pb["calls"] += 1
            pb["tokens"] += c.total_tokens
            pb["cost_usd"] = round(pb["cost_usd"] + c.cost_usd, 6)
            if c.status != "success":
                pb["errors"] += 1

            cb = call_type_breakdown[c.call_name]
            cb["calls"] += 1
            cb["input_tokens"] += c.input_tokens
            cb["output_tokens"] += c.output_tokens
            cb["cost_usd"] = round(cb["cost_usd"] + c.cost_usd, 6)

        total_runs = len(traces)
        blocked_runs = sum(1 for t in traces if t.guardrail_blocked)
        total_in = sum(t.total_input_tokens for t in traces)
        total_out = sum(t.total_output_tokens for t in traces)
        total_tokens = sum(t.total_tokens for t in traces)
        total_cost = round(sum(t.total_cost_usd for t in traces), 6)
        avg_latency = int(sum(t.total_latency_ms for t in traces) / total_runs) if total_runs else 0
        faith_vals = [t.faithfulness_pct for t in traces if t.faithfulness_pct is not None]
        avg_faith = round(sum(faith_vals) / len(faith_vals), 1) if faith_vals else 100.0

        trace_list = [
            {
                "trace_id": t.trace_id,
                "timestamp": t.created_at.isoformat() if t.created_at else "",
                "dataset_name": t.dataset_name or "N/A",
                "question": t.question_redacted,
                "intent_mode": t.intent_mode or "unknown",
                "active_provider": t.active_provider or "local",
                "status": t.status,
                "guardrail_blocked": t.guardrail_blocked,
                "guardrail_reason": t.guardrail_reason,
                "faithfulness_pct": t.faithfulness_pct,
                "ml_mape_pct": t.ml_mape_pct,
                "input_tokens": t.total_input_tokens,
                "output_tokens": t.total_output_tokens,
                "total_tokens": t.total_tokens,
                "cost_usd": round(t.total_cost_usd, 6),
                "latency_ms": t.total_latency_ms,
                "langfuse_synced": t.langfuse_synced,
                "execution_steps": t.execution_steps or [],
                "guardrail_checks": t.guardrail_checks or {},
                "llm_calls": calls_by_trace.get(t.trace_id, []),
            }
            for t in traces
        ]

        return {
            "langfuse_enabled": is_langfuse_enabled(),
            "langfuse_url": os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
            "kill_switch_active": is_kill_switch_active() if is_admin else None,
            "summary": {
                "total_runs": total_runs,
                "blocked_runs": blocked_runs,
                "block_rate_pct": round((blocked_runs / total_runs) * 100, 1) if total_runs else 0.0,
                "total_input_tokens": total_in,
                "total_output_tokens": total_out,
                "total_tokens": total_tokens,
                "total_cost_usd": total_cost,
                "avg_latency_ms": avg_latency,
                "avg_faithfulness_pct": avg_faith,
            },
            "by_provider": [
                {"name": k, **v} for k, v in provider_breakdown.items()
            ],
            "by_call_type": [
                {"call_name": k, **v} for k, v in call_type_breakdown.items()
            ],
            "traces": trace_list,
        }
    finally:
        db.close()


@router.post("/kill-switch")
def toggle_kill_switch(payload: KillSwitchPayload, current_user: dict = Depends(get_current_user)):
    db = SessionLocal()
    try:
        persisted_user = db.query(User).filter(User.id == current_user["user_id"]).first()
        if not persisted_user or persisted_user.role != "admin":
            raise HTTPException(status_code=403, detail="Only administrators can change the AI Kill Switch.")
    finally:
        db.close()
    state = set_kill_switch(payload.enabled)
    return {"kill_switch_active": state}
