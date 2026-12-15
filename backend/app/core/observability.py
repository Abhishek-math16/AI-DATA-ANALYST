import contextvars
import os
import uuid
from typing import Any, Dict, List, Optional

from backend.app.core.database import AgentTrace, LLMCallLog, SessionLocal, SystemConfig

# Pricing per 1,000,000 tokens (USD) — customize to match your enterprise contracts
MODEL_PRICING_PER_1M: Dict[str, Dict[str, float]] = {
    # Gemini models
    "gemini-3.5-flash-lite": {"input": 0.10, "output": 0.40},
    "gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40},
    "gemini-2.5-flash": {"input": 0.30, "output": 2.50},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00},
    # TCS / OpenAI-compatible enterprise models
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "tcs-default": {"input": 0.50, "output": 1.50},
    # Local Ollama (zero cloud cost)
    "ollama": {"input": 0.0, "output": 0.0},
}

_current_calls_var: contextvars.ContextVar[Optional[List[Dict[str, Any]]]] = contextvars.ContextVar(
    "current_llm_calls", default=None
)

_langfuse_client = None
_langfuse_checked = False


def get_langfuse_client():
    """Returns verified Langfuse client using Windows system SSL certs."""
    global _langfuse_client, _langfuse_checked
    if _langfuse_checked:
        return _langfuse_client
    _langfuse_checked = True

    pub = (os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip()
    sec = (os.getenv("LANGFUSE_SECRET_KEY") or "").strip()
    if not pub or not sec:
        return None

    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception as exc:
        print(f"[Observability] truststore injection skipped: {exc}")

    try:
        from langfuse import get_client
        client = get_client()
        if not client.auth_check():
            print("[Observability] Langfuse auth_check() failed. Verify keys and LANGFUSE_BASE_URL.")
            return None
        _langfuse_client = client
    except Exception as exc:
        print(f"[Observability] Langfuse init failed: {exc}")
        _langfuse_client = None
    return _langfuse_client


def is_langfuse_enabled() -> bool:
    return get_langfuse_client() is not None


def estimate_tokens(text: str) -> int:
    """Fast token estimator (~4 chars/token) used when a provider omits usage_metadata."""
    if not text:
        return 0
    return max(1, len(str(text)) // 4)


def calculate_cost_usd(provider: str, model_name: str, input_tokens: int, output_tokens: int) -> float:
    prov = (provider or "").lower()
    if "ollama" in prov or "offline" in prov:
        return 0.0
    m_lower = (model_name or "").lower()
    rates = None
    for key, val in MODEL_PRICING_PER_1M.items():
        if key in m_lower:
            rates = val
            break
    if not rates:
        rates = MODEL_PRICING_PER_1M["tcs-default"] if "tcs" in prov else {"input": 0.15, "output": 0.60}
    cost = (input_tokens / 1_000_000.0) * rates["input"] + (output_tokens / 1_000_000.0) * rates["output"]
    return round(cost, 6)


def start_trace_context() -> str:
    """Initializes a fresh per-request LLM call collector and returns a new trace_id."""
    _current_calls_var.set([])
    return uuid.uuid4().hex


def record_llm_call(
    call_name: str,
    provider: str,
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    status: str = "success",
    error_message: Optional[str] = None,
) -> None:
    """Appends an LLM call metric to the current request's trace collector."""
    calls = _current_calls_var.get()
    if calls is None:
        return
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    cost = calculate_cost_usd(provider, model_name, in_tok, out_tok) if status == "success" else 0.0
    calls.append({
        "call_name": call_name,
        "provider": provider,
        "model_name": model_name,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "total_tokens": in_tok + out_tok,
        "cost_usd": cost,
        "latency_ms": int(latency_ms),
        "status": status,
        "error_message": error_message,
    })


def get_collected_calls() -> List[Dict[str, Any]]:
    return list(_current_calls_var.get() or [])


def is_kill_switch_active() -> bool:
    db = SessionLocal()
    try:
        row = db.query(SystemConfig).filter(SystemConfig.key == "ai_kill_switch").first()
        return row is not None and row.value.lower() == "true"
    finally:
        db.close()


def set_kill_switch(enabled: bool) -> bool:
    db = SessionLocal()
    try:
        row = db.query(SystemConfig).filter(SystemConfig.key == "ai_kill_switch").first()
        val = "true" if enabled else "false"
        if row:
            row.value = val
        else:
            db.add(SystemConfig(key="ai_kill_switch", value=val))
        db.commit()
        return enabled
    finally:
        db.close()


def persist_trace_and_sync_langfuse(
    trace_id: str,
    session_id: str,
    user_email: Optional[str],
    dataset_name: Optional[str],
    question_redacted: str,
    final_state: Dict[str, Any],
    total_latency_ms: int,
) -> Dict[str, Any]:
    """Saves trace + all child LLM calls to SQLite and exports to Langfuse if configured."""
    calls = get_collected_calls()
    total_in = sum(c["input_tokens"] for c in calls)
    total_out = sum(c["output_tokens"] for c in calls)
    total_tok = total_in + total_out
    total_cost = round(sum(c["cost_usd"] for c in calls), 6)

    badges = final_state.get("verification_badges") or {}
    blocked = bool(final_state.get("guardrail_blocked"))
    ml_fc = final_state.get("ml_forecast") or {}
    faithfulness = badges.get("faithfulness_pct")
    ml_mape = ml_fc.get("mape_pct") if ml_fc.get("success") else None
    status = "blocked" if blocked else "error" if final_state.get("execution_error") or final_state.get("sql_error") else "completed"

    # 1. Sync to Langfuse (non-blocking; safe if keys are blank)
    lf_synced = False
    lf = get_langfuse_client()
    if lf is not None:
        try:
            with lf.start_as_current_observation(
                as_type="span",
                name="analyst_request",
                input={"question": question_redacted, "dataset": dataset_name},
                metadata={
                    "trace_id": trace_id,
                    "session_id": session_id,
                    "user_email": user_email,
                    "intent_mode": final_state.get("intent_mode"),
                    "guardrail_blocked": blocked,
                    "guardrail_checks": badges.get("guardrail_checks", {}),
                    "faithfulness_pct": faithfulness,
                    "governance_policy_version": "trust-assurance-v1",
                    "total_cost_usd": total_cost,
                },
            ) as root_span:
                for c in calls:
                    with lf.start_as_current_observation(
                        as_type="generation",
                        name=c["call_name"],
                        model=c["model_name"],
                        metadata={"provider": c["provider"], "status": c["status"], "latency_ms": c["latency_ms"]},
                    ) as gen:
                        gen.update(
                            usage_details={
                                "input_tokens": c["input_tokens"],
                                "output_tokens": c["output_tokens"],
                            },
                            cost_details={"total": c["cost_usd"]},
                        )
                root_span.update(output={"status": status, "active_provider": final_state.get("active_provider")})
            lf.flush()
            lf_synced = True
        except Exception as exc:
            print(f"[Observability] Langfuse export warning: {exc}")

    # 2. Always persist to SQLite for the built-in AI Monitor
    db = SessionLocal()
    try:
        trace_row = AgentTrace(
            trace_id=trace_id,
            session_id=session_id,
            user_email=user_email,
            dataset_name=dataset_name,
            question_redacted=question_redacted[:500],
            intent_mode=final_state.get("intent_mode"),
            active_provider=final_state.get("active_provider") or ("guardrail_blocked" if blocked else "local"),
            status=status,
            guardrail_blocked=blocked,
            guardrail_reason=final_state.get("guardrail_reason"),
            faithfulness_pct=float(faithfulness) if isinstance(faithfulness, (int, float)) else None,
            ml_mape_pct=float(ml_mape) if isinstance(ml_mape, (int, float)) else None,
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            total_tokens=total_tok,
            total_cost_usd=total_cost,
            total_latency_ms=int(total_latency_ms),
            execution_steps=final_state.get("execution_steps", []),
            guardrail_checks=badges.get("guardrail_checks", {}),
            langfuse_synced=lf_synced,
        )
        db.add(trace_row)
        for c in calls:
            db.add(LLMCallLog(trace_id=trace_id, **c))
        db.commit()
    finally:
        db.close()

    return {
        "trace_id": trace_id,
        "total_tokens": total_tok,
        "total_cost_usd": total_cost,
        "langfuse_synced": lf_synced,
    }
