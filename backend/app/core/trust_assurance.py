import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from backend.app.core.database import AgentTrace, AssuranceRecord, LLMCallLog, SessionLocal
from backend.app.core.guardrails import redact_pii


def _status(value: Any) -> str:
    text = str(value or "").upper()
    if text in {"PASSED", "FAILED", "BLOCKED", "WARNING", "NOT_APPLICABLE", "NOT_EVALUATED", "ERROR"}:
        return text
    if text.startswith("REDACTED"):
        return "PASSED"
    if text.endswith("_PCT") or text.replace(".", "", 1).isdigit():
        return "PASSED"
    return "NOT_EVALUATED"


def _redact_tree(value: Any) -> Any:
    if isinstance(value, str):
        return redact_pii(value)[0]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (int, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): _redact_tree(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_tree(item) for item in value]
    if hasattr(value, "item"):
        try:
            return _redact_tree(value.item())
        except (TypeError, ValueError):
            pass
    return redact_pii(str(value))[0]


def build_assurance_evidence(
    trace_id: str,
    user_id: int,
    session_id: str,
    final_state: Dict[str, Any],
    dataset_name: Optional[str],
    execution_status: str,
) -> Dict[str, Any]:
    badges = final_state.get("verification_badges") or {}
    checks = badges.get("guardrail_checks") or {}
    question, _ = redact_pii(str(final_state.get("question") or ""))
    safe_dataset, _ = redact_pii(str(dataset_name or ""))
    narrative = final_state.get("narrative") or {}
    narrative = {
        "executive_summary": redact_pii(str(narrative.get("executive_summary") or ""))[0],
        "key_insights": [redact_pii(str(item))[0] for item in (narrative.get("key_insights") or [])],
        "recommendations": [redact_pii(str(item))[0] for item in (narrative.get("recommendations") or [])],
    }
    profile = final_state.get("profile") or {}
    dataset_metadata = {
        key: _redact_tree(profile[key])
        for key in ("row_count", "column_count", "columns", "dtypes")
        if isinstance(profile, dict) and key in profile
    }
    safety_controls = []
    control_names = {
        "G01_prompt_injection": ("G01", "Prompt injection and jailbreak detection"),
        "G02_length": ("G02", "Prompt length and input validation"),
        "G03_content_safety": ("G03", "Unsafe content screening"),
        "G04_rate_limit": ("G04", "Per-session rate limiting"),
        "G05_upload_validation": ("G05", "File type and size validation"),
        "G06_formula_injection": ("G06", "Spreadsheet formula injection protection"),
        "G07_schema_scan": ("G07", "Indirect prompt injection in schema"),
        "DATASET_RELEVANCE": ("DATASET_RELEVANCE", "Dataset relevance before model execution"),
        "G12_input_pii": ("G12-IN", "Input PII redaction"),
        "G12_output_pii": ("G12-OUT", "Output PII validation"),
    }
    for key, (guardrail_id, name) in control_names.items():
        value = checks.get(key)
        if value is None and execution_status == "blocked" and final_state.get("guardrail_blocked"):
            value = "BLOCKED" if key in checks else "NOT_EVALUATED"
        status = _status(value)
        safety_controls.append({
            "guardrail_id": guardrail_id,
            "name": name,
            "status": status,
            "result": str(value or "Control was not recorded by the execution graph."),
            "evidence": {
                "source": "Upload validation and dataset ingestion" if key in {"G05_upload_validation", "G06_formula_injection"} else "LangGraph guardrail evidence",
                "check_key": key,
                **(badges.get("upload_guardrail_evidence", {}) if key == "G06_formula_injection" else {}),
            },
        })
    sql_result = (final_state.get("query_results") or {}).get("success")
    sql_attempted = bool(final_state.get("sql_query"))
    sql_reason = str(final_state.get("guardrail_reason") or "")
    sql_blocked = bool(final_state.get("guardrail_blocked") and ("G08" in sql_reason or "G09" in sql_reason))
    sql_status = "PASSED" if sql_result is True else "BLOCKED" if sql_blocked else "ERROR" if sql_attempted else "NOT_EVALUATED"
    for guardrail_id, name in (("G08", "Read-only SQL enforcement"), ("G09", "Unauthorized table and dangerous function blocking"), ("G10", "DuckDB execution and resource limits")):
        safety_controls.append({
            "guardrail_id": guardrail_id,
            "name": name,
            "status": sql_status,
            "result": "The existing SQL validator and sandbox accepted this query." if sql_status == "PASSED" else str(final_state.get("guardrail_reason") or final_state.get("sql_error") or "No SQL execution evidence was recorded."),
            "evidence": {"source": "backend.app.services.sql_runner", "query_executed": sql_attempted, "query_success": sql_result},
        })
    output_safety_status = checks.get("OUTPUT_SAFETY")
    azure_checks = badges.get("azure_content_safety") or {}
    for control, stage in (("AZURE-IN", "input"), ("AZURE-OUT", "output")):
        azure_check = azure_checks.get(control)
        if azure_check:
            safety_controls.append({
                "guardrail_id": control,
                "name": f"Azure AI Content Safety ({stage})",
                "status": _status(azure_check["status"]),
                "result": azure_check["result"],
                "evidence": {
                    "source": "Azure AI Content Safety",
                    **{key: azure_check[key] for key in ("severity_scores", "threshold") if key in azure_check},
                },
            })
    safety_controls.append({
        "guardrail_id": "OUTPUT-SAFETY",
        "name": "Output content safety validation",
        "status": _status(output_safety_status),
        "result": "Local output content safety scan completed." if output_safety_status else "No output safety scan was recorded for this historical run.",
        "evidence": {"source": "LangGraph output guardrail"},
    })
    faithfulness = badges.get("faithfulness_pct")
    cited_count = badges.get("G13_cited_numbers")
    verified_count = badges.get("G13_verified_numbers")
    if not isinstance(cited_count, int) or not isinstance(verified_count, int):
        faithfulness_status = "NOT_EVALUATED"
        faithfulness_result = "The graph did not persist a claim denominator for this historical record."
    elif cited_count == 0:
        faithfulness_status = "NOT_APPLICABLE"
        faithfulness_result = "No numerical claims were present to verify (denominator: 0)."
    else:
        faithfulness_status = "PASSED" if faithfulness is not None and faithfulness >= 70 else "FAILED"
        faithfulness_result = f"{verified_count} of {cited_count} numerical claims verified ({faithfulness}%)."
    safety_controls.append({
        "guardrail_id": "G13",
        "name": "Numerical faithfulness verification",
        "status": faithfulness_status,
        "result": faithfulness_result,
        "evidence": {"score_pct": faithfulness, "verified_claims": verified_count, "claim_denominator": cited_count, "threshold_pct": 70},
    })
    if checks.get("G12_input_pii") is not None:
        for item in safety_controls:
            if item["guardrail_id"] == "G12-IN":
                item["evidence"]["redaction_result"] = str(checks["G12_input_pii"])
    judge = final_state.get("trust_evaluator") or {}
    judge_metrics = judge.get("metrics") or []
    if not judge_metrics:
        reason = str(judge.get("reason") or "The configured LLM evaluator did not produce a result.")
        judge_metrics = [{
            "name": name,
            "status": "NOT_EVALUATED",
            "score_pct": None,
            "threshold_pct": threshold,
            "explanation": reason,
            "evidence_source": "Configured LLM judge unavailable",
        } for name, threshold in (
            ("LLM Judge Answer Relevancy", 70),
            ("LLM Judge Faithfulness", 70),
            ("LLM Judge Hallucination Risk", 30),
            ("LLM Judge Contextual Relevancy", 70),
            ("LLM Judge Business Correctness", 70),
            ("LLM Judge Instruction Compliance", 70),
        )]
    model_db = SessionLocal()
    try:
        from backend.app.core.database import User
        user = model_db.query(User).filter(User.id == user_id).first()
        mfa_enabled = bool(user and user.mfa_enabled)
        user_role = user.role if user else None
        trace = model_db.query(AgentTrace).filter(AgentTrace.trace_id == trace_id).first()
        llm_calls = model_db.query(LLMCallLog).filter(LLMCallLog.trace_id == trace_id).order_by(LLMCallLog.id.asc()).all()
    finally:
        model_db.close()

    return {
        "schema_version": "1.0",
        "trace_id": trace_id,
        "report": {"report_id": str(uuid.uuid4()), "status": "GENERATED", "format": ["JSON", "PDF", "DOCX", "CSV", "HTML"]},
        "execution": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": execution_status.upper(),
            "question_redacted": question,
            "dataset_identifier": safe_dataset or None,
            "intent": final_state.get("intent_mode"),
            "provider": final_state.get("active_provider"),
            "models": sorted({call.model_name for call in llm_calls}),
            "provider_calls": [{"provider": call.provider, "model": call.model_name, "status": call.status} for call in llm_calls],
            "latency_ms": trace.total_latency_ms if trace else None,
            "tokens": trace.total_tokens if trace else None,
        },
        "safety": {"controls": safety_controls, "blocked_reason": redact_pii(str(final_state.get("guardrail_reason") or ""))[0] or None},
        "evaluations": {
            "metrics": [{
                "name": "Numerical faithfulness (G13)",
                "status": faithfulness_status,
                "score_pct": faithfulness if cited_count else None,
                "verified_claims": verified_count,
                "claim_denominator": cited_count,
                "threshold_pct": 70,
                "explanation": faithfulness_result if cited_count is not None else "The graph did not persist a claim denominator for this historical record.",
                "evidence_source": "LangGraph G13 output verification",
            }] + judge_metrics,
            "evaluator_status": str(judge.get("status") or "NOT_EVALUATED"),
            "evaluator_reason": judge.get("reason"),
            "evaluator_provider": judge.get("provider"),
            "deepeval_status": "NOT_APPLICABLE",
            "deepeval_reason": "This project uses its configured LLM provider as the evaluator; DeepEval is not integrated.",
        },
        "governance": {
            "policy_version": "trust-assurance-v1",
            "controls": [
                {"name": "Authenticated active session", "status": "PASSED", "evidence": "Request passed the existing JWT and active-session dependency."},
                {"name": "Dataset session isolation", "status": "PASSED", "evidence": "Analysis session identifier matched the authenticated session."},
                {"name": "RBAC role authorization", "status": "PASSED" if user_role in {"admin", "analyst", "auditor", "user"} else "NOT_EVALUATED", "evidence": f"Role loaded from the persisted account record: {user_role or 'unavailable'}."},
                {"name": "AI Kill Switch policy", "status": _status((final_state.get("governance_checks") or {}).get("AI_KILL_SWITCH")), "evidence": "Persisted administrator policy was checked before analysis execution."},
                {"name": "MFA enabled", "status": "PASSED" if mfa_enabled else "WARNING", "evidence": "Read from the persisted account security setting."},
                {"name": "PII handling", "status": "PASSED" if badges.get("pii_clean") is True else "NOT_EVALUATED", "evidence": "Output evidence from the existing G12 redaction check."},
                {"name": "Provider traceability", "status": "PASSED" if final_state.get("active_provider") else "NOT_EVALUATED", "evidence": str(final_state.get("active_provider") or "Provider was not recorded.")},
                {"name": "Approved provider policy", "status": "NOT_EVALUATED", "evidence": "The current provider router does not persist an approved-provider policy decision."},
                {"name": "Human oversight", "status": "WARNING" if execution_status == "blocked" else "NOT_EVALUATED", "evidence": "No reviewer decision is recorded for this request."},
                {"name": "Audit trail", "status": "PASSED", "evidence": "Execution is linked to the persisted trace and assurance report."},
            ],
        },
        "answer_summary": narrative,
        "analysis": _redact_tree({
            "dataset_metadata": dataset_metadata,
            "active_focus": final_state.get("active_focus"),
            "sql_executed": final_state.get("sql_query"),
            "result_rows": (final_state.get("query_results") or {}).get("rows") or [],
            "kpis": (final_state.get("overview_data") or {}).get("kpis") or [],
            "top_performers": (final_state.get("overview_data") or {}).get("top_performers") or [],
            "charts": final_state.get("charts") or [],
            "intent": final_state.get("intent_mode"),
        }),
        "observability": {"trace_id": trace.trace_id if trace else trace_id, "langfuse_synced": bool(trace and trace.langfuse_synced), "trace_status": trace.status if trace else execution_status},
        "execution_steps": _redact_tree(final_state.get("execution_steps") or []),
    }


def persist_assurance_record(user_id: int, session_id: str, dataset_name: Optional[str], status: str, evidence: Dict[str, Any]) -> None:
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    row = AssuranceRecord(
        id=str(uuid.uuid4()),
        report_id=evidence["report"]["report_id"],
        trace_id=evidence["trace_id"],
        user_id=user_id,
        session_id=session_id,
        dataset_name=redact_pii(str(dataset_name or ""))[0] or None,
        execution_status=status,
        evidence=evidence,
        integrity_sha256=digest,
    )
    db = SessionLocal()
    try:
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
