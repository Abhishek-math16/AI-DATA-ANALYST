# AI Trust & Assurance Architecture

## Existing system
The application runs a React/TypeScript client, FastAPI backend, SQLAlchemy persistence, a LangGraph analysis graph, DuckDB read-only dataset queries, provider routing, and a single Langfuse client. Existing `AgentTrace` and `LLMCallLog` rows are the source for observability and the graph already records input guardrail outcomes plus output PII/numerical faithfulness evidence.

## Extension design
- Preserve the existing analysis graph, response schema, BI dashboard, exports, and AI Monitor.
- Add an authenticated assurance record keyed by trace ID and owner. Persist its redacted evidence snapshot after each completed or blocked analysis.
- Derive safety status from graph guardrail evidence. Do not mark absent checks successful.
- Derive the numerical-faithfulness metric from the existing G13 result. Live answer quality scores come from the configured LLM judge.
- Derive governance evidence from the authenticated session, user-owned dataset session, graph controls, provider metadata, and existing kill-switch configuration.
- Generate JSON/PDF downloads from persisted evidence only. Exclude raw result rows and credentials.
- Scope user records to the authenticated owner. Restrict platform-wide governance controls to admins/auditors.

## Data flow
Authenticated request -> existing graph and guards -> existing trace persistence/Langfuse sync -> owner-scoped assurance snapshot/report record -> section APIs -> filtered dashboard and evidence detail/download.

## Boundaries
Langfuse remains optional. Local persistence is authoritative. External observability failures must not affect analysis or local assurance records. Existing analysis answers and export flows remain unchanged.

## DeepEval regression tests

The suite uses synthetic sales data to verify the generated SQL total for a region and date range. DeepEval then scores answer relevancy and faithfulness to the SQL results through the application's configured LLM router. The provider-backed test is opt-in and uses the existing `.env` provider configuration.

From the repository root, use a separate evaluation environment because DeepEval has its own dependency constraints.

```powershell
python -m venv .venv-eval
.\.venv-eval\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv-eval\Scripts\python.exe -m pip install -r backend/requirements-eval.txt
$env:RUN_DEEPEVAL = '1'
$env:DEEPEVAL_TELEMETRY_OPT_OUT = '1'
.\.venv-eval\Scripts\python.exe -m pytest backend/tests/test_deepeval_regression.py -q
```
