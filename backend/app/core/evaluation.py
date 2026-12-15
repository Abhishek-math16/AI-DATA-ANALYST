"""Runtime LLM-as-judge evaluation using the application's configured provider router."""
import json
from typing import Any

from pydantic import BaseModel, Field

from backend.app.core.llm_provider import invoke_llm
from backend.app.core.observability import get_collected_calls


class JudgeMetric(BaseModel):
    score_pct: float = Field(ge=0, le=100)
    explanation: str = Field(min_length=1, max_length=500)


class JudgeResult(BaseModel):
    answer_relevancy: JudgeMetric
    faithfulness: JudgeMetric
    hallucination: JudgeMetric
    contextual_relevancy: JudgeMetric
    business_correctness: JudgeMetric
    instruction_compliance: JudgeMetric


METRIC_CONFIG = (
    ("answer_relevancy", "LLM Judge Answer Relevancy", 70),
    ("faithfulness", "LLM Judge Faithfulness", 70),
    ("hallucination", "LLM Judge Hallucination Risk", 30),
    ("contextual_relevancy", "LLM Judge Contextual Relevancy", 70),
    ("business_correctness", "LLM Judge Business Correctness", 70),
    ("instruction_compliance", "LLM Judge Instruction Compliance", 70),
)


def _safe_context(final_state: dict[str, Any]) -> dict[str, Any]:
    query = final_state.get("query_results") or {}
    overview = final_state.get("overview_data") or {}
    forecast = final_state.get("ml_forecast") or {}
    profile = final_state.get("profile") or {}
    return {
        "dataset_schema": profile.get("columns", [])[:80] if isinstance(profile, dict) else [],
        "executed_sql": str(final_state.get("sql_query") or "")[:6000],
        "query_succeeded": query.get("success"),
        "query_columns": (query.get("columns") or [])[:80],
        "query_rows": (query.get("rows") or [])[:30],
        "kpis": (overview.get("kpis") or [])[:40] if isinstance(overview, dict) else [],
        "forecast": forecast,
    }


def evaluate_analysis(final_state: dict[str, Any]) -> dict[str, Any]:
    """Evaluate an analysis against execution evidence; return unavailable explicitly on failure."""
    if final_state.get("guardrail_blocked") or final_state.get("response_refused"):
        return {
            "status": "NOT_EVALUATED",
            "reason": "The request was blocked or refused; no analytical answer was evaluated.",
            "metrics": [],
        }
    if final_state.get("intent_mode") in {"local_analysis", "business_diagnostic", "forecast_ml"}:
        return {
            "status": "NOT_APPLICABLE",
            "reason": "A local analytical workflow and a fixed summary template produced this response.",
            "metrics": [],
        }
    narrative = final_state.get("narrative") or {}
    answer = "\n".join(
        str(item) for item in [
            narrative.get("executive_summary", ""),
            *(narrative.get("key_insights") or []),
            *(narrative.get("recommendations") or []),
        ] if item
    )[:12000]
    question = str(final_state.get("question") or "")[:4000]
    evidence = _safe_context(final_state)
    if not question.strip() or not answer.strip() or not evidence.get("query_succeeded"):
        return {"status": "NOT_EVALUATED", "reason": "A question, generated answer, and successful query evidence are required.", "metrics": []}

    prompt = (
        "Act as a strict, independent quality evaluator for a data analyst. Evaluate only the supplied answer and evidence. "
        "Do not reward unsupported claims. Scores are percentages from 0 to 100. For hallucination, score is HALLUCINATION RISK: "
        "0 means no unsupported claims; 100 means almost all claims are unsupported. Evaluate context relevance by whether the "
        "provided dataset/query evidence is relevant to the question. Evaluate business correctness against the evidence; do not "
        "invent an expected answer. Distinguish evidence-backed findings from clearly labeled hypotheses and proposed actions. "
        "For instruction compliance, check that each part of the question is answered or the evidence gap is explained. "
        "When the question calls for recommendations, judge whether the actions are specific, feasible, tied to the evidence, "
        "and measurable. Do not reward length by itself. Return concise, evidence-specific explanations.\n\n"
        f"Question:\n{question}\n\nAnswer:\n{answer}\n\nExecution evidence (JSON):\n"
        f"{json.dumps(evidence, ensure_ascii=False, default=str)[:24000]}"
    )
    calls_before = len(get_collected_calls())
    result, provider = invoke_llm(prompt, structured_schema=JudgeResult, call_name="trust_assurance_evaluator")
    if not isinstance(result, JudgeResult) or provider == "offline_deterministic":
        failures = []
        for call in get_collected_calls()[calls_before:]:
            if call.get("call_name") != "trust_assurance_evaluator" or call.get("status") != "error":
                continue
            detail = str(call.get("error_message") or "").lower()
            if "rate limit" in detail or "ratelimit" in detail or "429" in detail:
                category = "rate limit or quota exceeded"
            elif "401" in detail or "unauthorized" in detail or "api key" in detail:
                category = "authentication/configuration rejected"
            elif "refused" in detail or "connection error" in detail or "connecterror" in detail:
                category = "provider endpoint unreachable"
            elif "timeout" in detail or "timed out" in detail:
                category = "provider request timed out"
            else:
                category = "provider request failed"
            failure = f"{call.get('provider', 'provider')}: {category}"
            if failure not in failures:
                failures.append(failure)
        reason = "No configured LLM provider completed the evaluation."
        if failures:
            reason += " " + "; ".join(failures) + "."
        return {"status": "NOT_EVALUATED", "reason": reason, "provider": provider, "metrics": []}

    metrics = []
    for key, label, threshold in METRIC_CONFIG:
        metric = getattr(result, key)
        score = min(100.0, max(0.0, float(metric.score_pct)))
        passed = score <= threshold if key == "hallucination" else score >= threshold
        metrics.append({
            "name": label,
            "status": "PASSED" if passed else "FAILED",
            "score_pct": round(score, 1),
            "threshold_pct": threshold,
            "explanation": metric.explanation.strip(),
            "evidence_source": "Configured LLM judge compared answer with persisted query/KPI/forecast evidence",
        })
    return {"status": "COMPLETED", "reason": None, "provider": provider, "metrics": metrics}
