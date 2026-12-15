"""Opt-in answer quality checks using synthetic sales data and the app's providers."""

import asyncio
import json
import os

import pandas as pd
import pytest

from agents.graph import sql_agent_node, writer_and_guardrail_node
from backend.app.core.llm_provider import invoke_llm
from backend.app.services.sql_runner import execute_duckdb_query


@pytest.fixture
def sales_path(tmp_path):
    path = tmp_path / "sales.parquet"
    pd.DataFrame(
        [
            ("2025-12-31", "East", 800),
            ("2026-01-01", "East", 120),
            ("2026-01-31", "East", 80),
            ("2026-02-01", "East", 400),
            ("2026-01-15", "West", 300),
        ],
        columns=["sale_date", "region", "revenue"],
    ).to_parquet(path, index=False)
    return str(path)


QUESTION = "What was the total revenue in the East region in January 2026?"
EXPECTED_TOTAL = 200


def test_sales_reference_query(sales_path):
    result = execute_duckdb_query(
        sales_path,
        "SELECT SUM(revenue) AS total FROM dataset WHERE region = 'East' "
        "AND sale_date >= '2026-01-01' AND sale_date < '2026-02-01'",
    )
    assert result["success"], result["error"]
    assert result["rows"] == [{"total": EXPECTED_TOTAL}]


@pytest.mark.skipif(os.getenv("RUN_DEEPEVAL") != "1", reason="Requires opt-in and a configured LLM provider")
def test_generated_sales_answer(sales_path, monkeypatch):
    monkeypatch.setenv("DEEPEVAL_TELEMETRY_OPT_OUT", "1")
    from deepeval.metrics import AnswerRelevancyMetric, FaithfulnessMetric
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase

    class RouterJudge(DeepEvalBaseLLM):
        def load_model(self):
            return invoke_llm

        def generate(self, prompt, schema=None):
            result, provider = self.load_model()(
                prompt, structured_schema=schema, call_name="deepeval_regression_judge"
            )
            if result is None:
                raise RuntimeError(f"DeepEval judge provider unavailable ({provider})")
            return result

        async def a_generate(self, prompt, schema=None):
            return await asyncio.to_thread(self.generate, prompt, schema)

        def get_model_name(self):
            return "Application LLM router"

    state = {
        "question": QUESTION,
        "parquet_path": sales_path,
        "profile": {"columns": ["sale_date", "region", "revenue"]},
        "overview_data": {"kpis": []},
        "intent_mode": "sql",
    }
    state.update(sql_agent_node(state))
    query = state["query_results"]
    assert query["success"], state.get("sql_error")
    assert len(query["rows"]) == 1 and len(query["columns"]) == 1, query["rows"]
    assert query["rows"][0][query["columns"][0]] == EXPECTED_TOTAL

    # Check the writer's own provider, since it can otherwise report the SQL provider on fallback.
    writer_state = {**state, "active_provider": "offline_deterministic"}
    written = writer_and_guardrail_node(writer_state)
    assert written["active_provider"] != "offline_deterministic", "The writer provider was unavailable"
    assert not written["response_refused"]
    narrative = written["narrative"]
    test_case = LLMTestCase(
        input=QUESTION,
        actual_output="\n".join([
            narrative["executive_summary"],
            *narrative["key_insights"],
            *narrative["recommendations"],
        ]),
        retrieval_context=[json.dumps({"sql": state["sql_query"], "rows": query["rows"]})],
    )
    judge = RouterJudge()
    failures = []
    for metric in (
        AnswerRelevancyMetric(model=judge, threshold=0.7, async_mode=False),
        FaithfulnessMetric(model=judge, threshold=0.7, async_mode=False),
    ):
        metric.measure(test_case)
        if not metric.is_successful():
            failures.append(f"{metric.__class__.__name__}: {metric.score:.2f}. {metric.reason}")
    assert not failures, "\n".join(failures)
