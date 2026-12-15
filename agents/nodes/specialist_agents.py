import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import duckdb
import numpy as np
import pandas as pd

from agents.analytics_engine import compute_overview_kpis_and_top10


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _load_filtered_df(parquet_path: str, active_focus: Optional[str] = None) -> pd.DataFrame:
    con = duckdb.connect(database=":memory:")
    try:
        con.execute("SET memory_limit='512MB'")
        con.execute("SET threads=2")
        safe_path = parquet_path.replace("\\", "/")
        con.execute(f"CREATE VIEW dataset AS SELECT * FROM read_parquet('{safe_path}')")
        df = con.execute("SELECT * FROM dataset").fetchdf()
    finally:
        con.close()

    if df.empty or not active_focus:
        return df

    focus_lower = str(active_focus).strip().lower()
    mask = pd.Series(False, index=df.index)
    for col in df.columns:
        if not pd.api.types.is_numeric_dtype(df[col]):
            mask = mask | df[col].astype(str).str.lower().eq(focus_lower)
    return df[mask] if mask.any() else df


def _classify_cols(df: pd.DataFrame) -> Tuple[List[str], List[str], List[str]]:
    num_cols: List[str] = []
    cat_cols: List[str] = []
    date_cols: List[str] = []
    id_hints = ("id", "uuid", "code", "zip", "postal", "phone", "email")

    for col in df.columns:
        s = df[col]
        cl = str(col).lower()
        if any(h == cl or cl.endswith(f"_{h}") for h in id_hints):
            continue
        if pd.api.types.is_datetime64_any_dtype(s) or any(
            k in cl for k in ("date", "month", "year", "quarter", "order_date", "ship_date")
        ):
            parsed = pd.to_datetime(s, errors="coerce")
            if parsed.notna().sum() >= max(5, int(len(s) * 0.3)):
                date_cols.append(col)
                continue
        if pd.api.types.is_numeric_dtype(s):
            if s.nunique(dropna=True) > 1:
                num_cols.append(col)
        else:
            nunique = s.nunique(dropna=True)
            if 2 <= nunique <= 60:
                cat_cols.append(col)

    return num_cols, cat_cols, date_cols


def _pick_metric(num_cols: List[str], question: str = "") -> Optional[str]:
    q_low = question.lower()
    for col in num_cols:
        if col.lower() in q_low or col.lower().replace("_", " ") in q_low:
            return col
    for key in ("gross_sales", "revenue", "sales", "profit", "amount", "total", "quantity", "price"):
        for col in num_cols:
            if key in col.lower():
                return col
    return num_cols[0] if num_cols else None


def _append_step(
    state: Dict[str, Any],
    step: str,
    t0: float,
    detail: str,
    status: str = "completed",
) -> List[Dict[str, Any]]:
    steps = list(state.get("execution_steps") or [])
    steps.append({
        "step": step,
        "status": status,
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "detail": detail,
    })
    return steps


# =============================================================================
# 1. DATA QUALITY AGENT (100% Local)
# =============================================================================
def data_quality_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    df = _load_filtered_df(state["parquet_path"], state.get("active_focus"))
    overview = compute_overview_kpis_and_top10(state["parquet_path"], state.get("active_focus"))

    total_rows = int(len(df))
    total_cols = int(len(df.columns))
    total_cells = max(1, total_rows * max(1, total_cols))
    missing_cells = int(df.isna().sum().sum()) if total_rows else 0
    missing_pct = round((missing_cells / total_cells) * 100, 2)
    dup_rows = int(df.duplicated().sum()) if total_rows else 0
    dup_pct = round((dup_rows / max(1, total_rows)) * 100, 2)

    constant_cols = [c for c in df.columns if df[c].nunique(dropna=True) <= 1]
    skewed_cols: List[Dict[str, Any]] = []
    col_rows: List[Dict[str, Any]] = []

    for col in df.columns:
        null_cnt = int(df[col].isna().sum())
        null_p = round((null_cnt / max(1, total_rows)) * 100, 2)
        uniq = int(df[col].nunique(dropna=True))
        skew_val = None
        if pd.api.types.is_numeric_dtype(df[col]) and uniq > 2:
            sv = _safe_float(df[col].skew())
            skew_val = round(sv, 2)
            if abs(sv) >= 2.0:
                skewed_cols.append({"column": col, "skewness": skew_val})

        col_rows.append({
            "column": col,
            "missing_count": null_cnt,
            "missing_pct": null_p,
            "unique_values": uniq,
            "status": "Constant" if uniq <= 1 else ("High Missing" if null_p >= 20 else "Healthy"),
        })

    col_rows.sort(key=lambda r: r["missing_pct"], reverse=True)
    health_score = max(
        0,
        min(
            100,
            round(100 - (missing_pct * 1.5) - (dup_pct * 1.2) - (len(constant_cols) * 3)),
        ),
    )

    quality_report = {
        "health_score": health_score,
        "total_rows": total_rows,
        "total_columns": total_cols,
        "missing_cells": missing_cells,
        "missing_pct": missing_pct,
        "duplicate_rows": dup_rows,
        "duplicate_pct": dup_pct,
        "constant_columns": constant_cols,
        "skewed_columns": skewed_cols[:8],
        "top_missing_columns": col_rows[:12],
    }

    detail = (
        f"Health Score {health_score}/100 · {missing_pct}% missing cells · "
        f"{dup_rows:,} duplicate rows · {len(constant_cols)} constant columns"
    )
    return {
        "overview_data": overview,
        "data_quality": quality_report,
        "query_results": {
            "success": True,
            "columns": list(col_rows[0].keys()) if col_rows else [],
            "rows": col_rows[:20],
        },
        "sql_query": "-- Local Data Quality & Health Agent (DuckDB / Pandas)",
        "execution_steps": _append_step(state, "Data Quality Agent", t0, detail),
    }


# =============================================================================
# 2. STATISTICS & PARETO AGENT (100% Local)
# =============================================================================
def statistics_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    df = _load_filtered_df(state["parquet_path"], state.get("active_focus"))
    overview = compute_overview_kpis_and_top10(state["parquet_path"], state.get("active_focus"))
    num_cols, cat_cols, date_cols = _classify_cols(df)
    metric = _pick_metric(num_cols, state.get("question", ""))

    # 1. Summary stats across top numeric metrics
    summary_stats: List[Dict[str, Any]] = []
    for col in num_cols[:6]:
        s = df[col].dropna()
        if s.empty:
            continue
        summary_stats.append({
            "metric": col,
            "total": round(_safe_float(s.sum()), 2),
            "mean": round(_safe_float(s.mean()), 2),
            "median": round(_safe_float(s.median()), 2),
            "std_dev": round(_safe_float(s.std()), 2),
            "min": round(_safe_float(s.min()), 2),
            "max": round(_safe_float(s.max()), 2),
        })

    # 2. Top numeric correlations
    correlations: List[Dict[str, Any]] = []
    if len(num_cols) >= 2:
        corr_df = df[num_cols[:8]].corr(numeric_only=True)
        for i in range(len(corr_df.columns)):
            for j in range(i + 1, len(corr_df.columns)):
                c1, c2 = corr_df.columns[i], corr_df.columns[j]
                r_val = _safe_float(corr_df.iloc[i, j])
                if abs(r_val) >= 0.25:
                    correlations.append({
                        "metric_a": c1,
                        "metric_b": c2,
                        "correlation": round(r_val, 3),
                        "direction": "Positive" if r_val > 0 else "Negative",
                    })
        correlations.sort(key=lambda x: abs(x["correlation"]), reverse=True)

    # 3. Pareto (80/20) breakdown
    pareto_rows: List[Dict[str, Any]] = []
    pareto_dim = cat_cols[0] if cat_cols else None
    if pareto_dim and metric:
        grp = (
            df.groupby(pareto_dim, dropna=False)[metric]
            .sum()
            .reset_index()
            .sort_values(metric, ascending=False)
            .head(15)
        )
        total_m = max(1e-9, _safe_float(grp[metric].sum()))
        cum = 0.0
        for _, row in grp.iterrows():
            val = _safe_float(row[metric])
            share = (val / total_m) * 100
            cum += share
            pareto_rows.append({
                pareto_dim: str(row[pareto_dim]),
                metric: round(val, 2),
                "share_pct": round(share, 2),
                "cumulative_pct": round(cum, 2),
            })

    # 4. Period-over-Period Growth (MoM)
    mom_growth: List[Dict[str, Any]] = []
    if date_cols and metric:
        ts = df[[date_cols[0], metric]].copy()
        ts["_period"] = pd.to_datetime(ts[date_cols[0]], errors="coerce").dt.to_period("M").astype(str)
        ts = ts[ts["_period"] != "NaT"].groupby("_period")[metric].sum().reset_index().sort_values("_period")
        if len(ts) >= 2:
            ts["mom_pct"] = ts[metric].pct_change() * 100
            for _, row in ts.tail(12).iterrows():
                mom_growth.append({
                    "period": str(row["_period"]),
                    metric: round(_safe_float(row[metric]), 2),
                    "mom_growth_pct": round(_safe_float(row["mom_pct"]), 2) if pd.notna(row["mom_pct"]) else None,
                })

    stats_summary = {
        "primary_metric": metric,
        "pareto_dimension": pareto_dim,
        "summary_stats": summary_stats,
        "top_correlations": correlations[:6],
        "pareto_breakdown": pareto_rows[:10],
        "mom_growth": mom_growth[-6:],
    }

    rows_for_viz = pareto_rows if pareto_rows else summary_stats
    detail = (
        f"Computed stats for {len(summary_stats)} metrics, {len(correlations[:6])} key correlations, "
        f"and Pareto 80/20 on {pareto_dim or 'numeric summary'}"
    )
    return {
        "overview_data": overview,
        "stats_summary": stats_summary,
        "query_results": {
            "success": True,
            "columns": list(rows_for_viz[0].keys()) if rows_for_viz else [],
            "rows": rows_for_viz,
        },
        "sql_query": "-- Local Statistics, Correlation & Pareto Agent (Pandas / NumPy)",
        "execution_steps": _append_step(state, "Statistics & Pareto Agent", t0, detail),
    }


# =============================================================================
# 3. ANOMALY DETECTION AGENT (100% Local IQR + Z-Score)
# =============================================================================
def anomaly_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    df = _load_filtered_df(state["parquet_path"], state.get("active_focus"))
    overview = compute_overview_kpis_and_top10(state["parquet_path"], state.get("active_focus"))
    num_cols, cat_cols, date_cols = _classify_cols(df)
    metric = _pick_metric(num_cols, state.get("question", ""))

    flagged_rows: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {"metric": metric, "outlier_count": 0, "outlier_pct": 0.0}

    if metric and not df.empty:
        s = df[metric].dropna()
        if len(s) >= 10:
            q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
            iqr = q3 - q1
            low_fence = q1 - 1.5 * iqr
            high_fence = q3 + 1.5 * iqr
            mean_v = _safe_float(s.mean())
            std_v = max(1e-9, _safe_float(s.std(), 1.0))

            z_scores = (df[metric] - mean_v) / std_v
            outlier_mask = (df[metric] < low_fence) | (df[metric] > high_fence) | (z_scores.abs() >= 3.0)
            outliers_df = df[outlier_mask].copy()
            outliers_df["_zscore"] = z_scores[outlier_mask]
            outliers_df["_abs_z"] = outliers_df["_zscore"].abs()
            outliers_df = outliers_df.sort_values("_abs_z", ascending=False).head(15)

            label_col = cat_cols[0] if cat_cols else (date_cols[0] if date_cols else None)
            for idx, row in outliers_df.iterrows():
                z = round(_safe_float(row["_zscore"]), 2)
                val = round(_safe_float(row[metric]), 2)
                flagged_rows.append({
                    "segment": str(row[label_col]) if label_col else f"Row {idx}",
                    metric: val,
                    "z_score": z,
                    "anomaly_type": "High Spike" if z > 0 else "Sudden Drop",
                })

            out_count = int(outlier_mask.sum())
            summary = {
                "metric": metric,
                "outlier_count": out_count,
                "outlier_pct": round((out_count / max(1, len(df))) * 100, 2),
                "iqr_lower_bound": round(low_fence, 2),
                "iqr_upper_bound": round(high_fence, 2),
                "mean": round(mean_v, 2),
                "top_anomalies": flagged_rows[:10],
            }

    detail = (
        f"Scanned {len(df):,} records on '{metric}' via IQR + Z-Score — "
        f"flagged {summary['outlier_count']:,} anomalies ({summary['outlier_pct']}%)"
    )
    return {
        "overview_data": overview,
        "anomalies": summary,
        "query_results": {
            "success": True,
            "columns": list(flagged_rows[0].keys()) if flagged_rows else [],
            "rows": flagged_rows,
        },
        "sql_query": "-- Local Anomaly Detection Agent (IQR & Z-Score)",
        "execution_steps": _append_step(state, "Anomaly Detection Agent", t0, detail),
    }


# =============================================================================
# 4. CLARIFICATION (HITL) AGENT (100% Local Ambiguity Resolver)
# =============================================================================
VAGUE_PROMPT_REGEX = re.compile(
    r"^(?:analy[sz]e(?:\s+this|\s+it)?|compare(?:\s+them|\s+this)?|check(?:\s+this|\s+it)?|"
    r"show(?:\s+me)?\s+(?:top|best|worst|chart|graph|data|trends?)|help|what\s+next)\??$",
    re.IGNORECASE,
)


def is_ambiguous_question(question: str, active_focus: Optional[str]) -> bool:
    q = question.strip()
    if VAGUE_PROMPT_REGEX.match(q):
        return True
    words = q.split()
    if len(words) <= 2 and not active_focus and q.lower() not in ("overview", "summary", "kpis", "dashboard"):
        return True
    return False


def clarification_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    cols = [
        c.get("name", str(c)) if isinstance(c, dict) else str(c)
        for c in (state.get("profile") or {}).get("columns", [])
    ]
    sample_cols = cols[:6]
    col_hint = ", ".join(sample_cols) if sample_cols else "your dataset columns"

    follow_ups = [
        "What is this dataset about? Show KPIs and top 10 performers",
        "Check data quality, missing values, and duplicate rows",
        "Find anomalies and outliers in the primary metric",
    ]
    if len(sample_cols) >= 2:
        follow_ups[0] = f"Compare {sample_cols[1]} across {sample_cols[0]}"
    if state.get("local_summary"):
        follow_ups = ["Top 3 products", "Customer demographics by segment"]

    narrative = {
        "executive_summary": state.get("local_summary") or (
            f"Your request ('{state['question']}') is a bit broad, so I want to confirm before running a query. "
            f"Which metric or dimension would you like to focus on? Available fields include: {col_hint}."
        ),
        "key_insights": [] if state.get("local_summary") else [
            "Clarifying the target metric or segment avoids inaccurate assumptions.",
            f"Detected {len(cols)} columns in your active dataset ready for analysis.",
        ],
        "recommendations": [] if state.get("local_summary") else [
            "Pick one of the suggested follow-up questions below, or specify a metric and grouping column.",
        ],
        "follow_up_questions": follow_ups,
    }

    return {
        "narrative": narrative,
        "charts": [],
        "query_results": {"success": False, "columns": [], "rows": []},
        "active_provider": "clarification_hitl",
        "verification_badges": {
            **(state.get("verification_badges") or {}),
            "sql_valid": False,
            "numbers_verified": True,
            "pii_clean": True,
        },
        "execution_steps": _append_step(
            state,
            "Clarification Agent (HITL)",
            t0,
            "Detected ambiguous request — asked user to clarify target metric/dimension",
            status="warning",
        ),
    }


# =============================================================================
# 5. CRITIC / VERIFIER AGENT (Bounded Retry & Result Sanity Gate)
# =============================================================================
def critic_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    intent = state.get("intent_mode", "analytical_drilldown")
    sql_error = state.get("sql_error")
    retry_count = state.get("retry_count", 0)
    rows = (state.get("query_results") or {}).get("rows", [])
    fc = state.get("ml_forecast") or {}

    issues: List[str] = []
    decision = "approved"
    step_status = "completed"

    if state.get("guardrail_blocked"):
        decision = "blocked"
        step_status = "blocked"
        detail = "Blocked by upstream guardrail — skipping execution"
    elif intent == "analytical_drilldown" and sql_error:
        if retry_count < 2:
            decision = "retry_sql"
            step_status = "warning"
            detail = f"SQL execution failed (attempt {retry_count}/2) — routing back to SQL Agent for self-correction"
        else:
            decision = "exhausted"
            step_status = "warning"
            issues.append(f"SQL retry budget exhausted: {sql_error}")
            detail = "SQL retry budget exhausted (2/2) — returning transparent error notice"
    else:
        if intent == "forecast_ml" and fc.get("success"):
            if fc.get("low_confidence"):
                issues.append("Backtest error or limited validation at the requested horizon reduces forecast confidence.")
                step_status = "warning"
        if not rows and intent not in ("forecast_ml", "dashboard_builder"):
            issues.append("Query returned 0 matching rows for the current filter/criteria")
            step_status = "warning"

        detail = (
            f"Verified {len(rows)} result rows · " + ("; ".join(issues) if issues else "All sanity checks passed")
        )

    return {
        "critic_report": {
            "decision": decision,
            "issues": issues,
            "row_count": len(rows),
        },
        "execution_steps": _append_step(state, "Critic & Result Verifier Agent", t0, detail, step_status),
    }
