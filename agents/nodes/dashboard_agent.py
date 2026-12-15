import math
import time
from typing import Any, Dict, List, Optional

import duckdb
import numpy as np
import pandas as pd

from agents.analytics_engine import compute_overview_kpis_and_top10


def _pretty_label(col: str) -> str:
    return str(col).replace("_", " ").strip().title()


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _classify_columns(df: pd.DataFrame) -> Dict[str, List[str]]:
    numeric_cols: List[str] = []
    categorical_cols: List[str] = []
    date_cols: List[str] = []

    id_hints = ("id", "uuid", "code", "zip", "postal", "phone", "email", "address", "url")
    low_priority_cats = ("status", "flag", "is_", "has_", "currency", "gender")

    for col in df.columns:
        series = df[col]
        col_lower = str(col).lower()

        if any(h == col_lower or col_lower.endswith(f"_{h}") for h in id_hints):
            continue

        if pd.api.types.is_datetime64_any_dtype(series) or any(
            k in col_lower for k in ("date", "month", "year", "quarter", "order_date", "ship_date", "created")
        ):
            parsed = pd.to_datetime(series, errors="coerce")
            if parsed.notna().sum() >= max(5, int(len(series) * 0.3)):
                date_cols.append(col)
                continue

        if pd.api.types.is_numeric_dtype(series):
            if series.nunique(dropna=True) > 1:
                numeric_cols.append(col)
        else:
            nunique = series.nunique(dropna=True)
            if 2 <= nunique <= 60:
                categorical_cols.append(col)

    def _cat_rank(c: str) -> int:
        cl = c.lower()
        if any(k in cl for k in ("category", "product", "item", "segment", "department")):
            return 0
        if any(k in cl for k in ("region", "country", "state", "city", "market", "channel", "brand")):
            return 1
        if any(k in cl for k in low_priority_cats):
            return 3
        return 2

    categorical_cols.sort(key=_cat_rank)
    return {
        "numeric": numeric_cols,
        "categorical": categorical_cols,
        "dates": date_cols,
    }


def _rank_metrics(numeric_cols: List[str]) -> List[str]:
    priority = (
        "gross_sales",
        "revenue",
        "sales",
        "net_sales",
        "total_profit",
        "profit",
        "margin",
        "amount",
        "quantity",
        "units",
        "discount",
        "cost",
        "price",
    )
    scored = []
    for col in numeric_cols:
        cl = col.lower()
        rank = len(priority)
        for idx, key in enumerate(priority):
            if key in cl:
                rank = idx
                break
        scored.append((rank, col))
    scored.sort(key=lambda x: x[0])
    return [c for _, c in scored[:6]]


def build_dynamic_dashboard(
    parquet_path: str,
    active_focus: Optional[str] = None,
    filters: Optional[Dict[str, str]] = None,
    selected_metric: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    granularity: str = "M",
) -> Dict[str, Any]:
    """Builds a Power BI-style multi-widget, multi-slicer, timeline-aware dashboard spec locally."""
    overview = compute_overview_kpis_and_top10(parquet_path, active_focus)
    granularity = granularity if granularity in ("M", "Q", "Y") else "M"

    con = duckdb.connect(database=":memory:")
    try:
        con.execute("SET memory_limit='512MB'")
        con.execute("SET threads=2")
        safe_path = parquet_path.replace("\\", "/")
        con.execute(f"CREATE VIEW dataset AS SELECT * FROM read_parquet('{safe_path}')")
        df = con.execute("SELECT * FROM dataset").fetchdf()
    finally:
        con.close()

    if df.empty:
        return {
            "enabled": True,
            "title": "Interactive BI Dashboard",
            "active_focus": active_focus,
            "kpis": overview.get("kpis", []),
            "widgets": [],
            "slicers": [],
            "available_metrics": [],
            "active_filters": filters or {},
            "date_range": None,
            "granularity": granularity,
            "matrix_rows": [],
        }

    cols_by_type = _classify_columns(df)
    ranked_metrics = _rank_metrics(cols_by_type["numeric"])
    cat_cols = cols_by_type["categorical"]
    date_cols = cols_by_type["dates"]

    # Build slicer options from full dataset BEFORE filtering
    slicers: List[Dict[str, Any]] = []
    for col in cat_cols[:4]:
        top_vals = [str(v) for v in df[col].dropna().value_counts().head(15).index.tolist()]
        if len(top_vals) >= 2:
            slicers.append({
                "column": col,
                "label": _pretty_label(col),
                "values": top_vals,
            })

    # Extract full dataset date bounds
    date_range: Optional[Dict[str, Any]] = None
    parsed_dates: Optional[pd.Series] = None
    if date_cols:
        dt_col = date_cols[0]
        parsed_dates = pd.to_datetime(df[dt_col], errors="coerce")
        valid_dates = parsed_dates.dropna()
        if not valid_dates.empty:
            min_str = valid_dates.min().strftime("%Y-%m-%d")
            max_str = valid_dates.max().strftime("%Y-%m-%d")
            sel_min = date_from if date_from else min_str
            sel_max = date_to if date_to else max_str
            date_range = {
                "column": dt_col,
                "label": _pretty_label(dt_col),
                "min": min_str,
                "max": max_str,
                "selected_min": sel_min,
                "selected_max": sel_max,
            }

    # Apply active_focus + slicer filters + timeline range
    filtered_df = df.copy()
    applied_filters: Dict[str, str] = {}

    if active_focus:
        focus_lower = str(active_focus).strip().lower()
        mask = pd.Series(False, index=filtered_df.index)
        for col in cat_cols:
            mask = mask | filtered_df[col].astype(str).str.lower().eq(focus_lower)
        if mask.any():
            filtered_df = filtered_df[mask]

    if filters:
        for col, val in filters.items():
            if col in filtered_df.columns and val and val != "__ALL__":
                filtered_df = filtered_df[filtered_df[col].astype(str) == str(val)]
                applied_filters[col] = str(val)

    if date_range and parsed_dates is not None and (date_from or date_to):
        sub_dates = parsed_dates.loc[filtered_df.index]
        dt_mask = sub_dates.notna()
        if date_from:
            dt_mask = dt_mask & (sub_dates >= pd.to_datetime(date_from))
        if date_to:
            dt_mask = dt_mask & (sub_dates <= pd.to_datetime(date_to))
        if dt_mask.any():
            filtered_df = filtered_df[dt_mask]

    if filtered_df.empty:
        filtered_df = df.copy()
        applied_filters = {}

    primary_metric = (
        selected_metric
        if selected_metric and selected_metric in ranked_metrics
        else (ranked_metrics[0] if ranked_metrics else None)
    )
    secondary_metric = next((m for m in ranked_metrics if m != primary_metric), None)

    # Dynamic KPI strip computed directly from filtered slice
    kpis: List[Dict[str, Any]] = []
    if primary_metric:
        total_val = _safe_float(filtered_df[primary_metric].sum())
        avg_val = _safe_float(filtered_df[primary_metric].mean())
        med_val = _safe_float(filtered_df[primary_metric].median())
        kpis.append({
            "label": f"Total {_pretty_label(primary_metric)}",
            "value": (
                f"{total_val / 1e6:,.2f}M"
                if abs(total_val) >= 1e6
                else f"{total_val / 1e3:,.2f}K"
                if abs(total_val) >= 1e3
                else f"{total_val:,.2f}"
            ),
            "subtext": f"{len(filtered_df):,} filtered records",
        })
        kpis.append({
            "label": f"Avg {_pretty_label(primary_metric)}",
            "value": f"{avg_val:,.2f}",
            "subtext": f"Median {med_val:,.2f}",
        })
    if secondary_metric:
        sec_total = _safe_float(filtered_df[secondary_metric].sum())
        ratio_text = ""
        prim_sum = _safe_float(filtered_df[primary_metric].sum()) if primary_metric else 0.0
        if prim_sum != 0 and "profit" in secondary_metric.lower():
            margin = (sec_total / prim_sum) * 100
            ratio_text = f"{margin:.1f}% of {_pretty_label(primary_metric)}"
        kpis.append({
            "label": f"Total {_pretty_label(secondary_metric)}",
            "value": (
                f"{sec_total / 1e6:,.2f}M"
                if abs(sec_total) >= 1e6
                else f"{sec_total / 1e3:,.2f}K"
                if abs(sec_total) >= 1e3
                else f"{sec_total:,.2f}"
            ),
            "subtext": ratio_text or f"Avg {_safe_float(filtered_df[secondary_metric].mean()):,.2f}",
        })
    if cat_cols and primary_metric:
        top_grp = filtered_df.groupby(cat_cols[0])[primary_metric].sum().sort_values(ascending=False)
        tot_grp = _safe_float(top_grp.sum())
        if not top_grp.empty and tot_grp > 0:
            leader = str(top_grp.index[0])
            share = (_safe_float(top_grp.iloc[0]) / tot_grp) * 100
            kpis.append({
                "label": f"Top {_pretty_label(cat_cols[0])}",
                "value": leader,
                "subtext": f"{share:.1f}% share",
            })

    widgets: List[Dict[str, Any]] = []
    gran_label = {"M": "Monthly", "Q": "Quarterly", "Y": "Yearly"}[granularity]

    # 1. Hero Time-Series Trend + Moving Average (Full Width)
    if date_cols and primary_metric:
        dt_col = date_cols[0]
        ts_df = filtered_df.copy()
        ts_df["_period"] = pd.to_datetime(ts_df[dt_col], errors="coerce").dt.to_period(granularity).astype(str)
        ts_df = ts_df[ts_df["_period"] != "NaT"]
        if len(ts_df["_period"].unique()) >= 2:
            trend = ts_df.groupby("_period")[primary_metric].sum().reset_index().sort_values("_period")
            y_vals = [round(_safe_float(v), 2) for v in trend[primary_metric].tolist()]
            ma_vals = [round(_safe_float(v), 2) for v in pd.Series(y_vals).rolling(3, min_periods=1).mean().tolist()]
            widgets.append({
                "id": "trend_hero",
                "title": f"{gran_label} {_pretty_label(primary_metric)} Trend & Moving Avg",
                "subtitle": f"{gran_label} trajectory across {len(trend)} periods ({_pretty_label(dt_col)})",
                "span": "full",
                "dimension": dt_col,
                "metric": primary_metric,
                "chart": {
                    "data": [
                        {
                            "type": "scatter",
                            "mode": "lines+markers",
                            "name": _pretty_label(primary_metric),
                            "x": trend["_period"].tolist(),
                            "y": y_vals,
                            "fill": "tozeroy",
                            "fillcolor": "rgba(23, 107, 99, 0.10)",
                            "line": {"color": "#176B63", "width": 2.5},
                        },
                        {
                            "type": "scatter",
                            "mode": "lines",
                            "name": "3-Period Moving Avg",
                            "x": trend["_period"].tolist(),
                            "y": ma_vals,
                            "line": {"color": "#E76F51", "width": 2, "dash": "dash"},
                        },
                    ],
                    "layout": {"xaxis": {"title": "Period"}, "yaxis": {"title": _pretty_label(primary_metric)}},
                },
            })

    # 2. Primary Business Dimension Ranked Bar + Share Donut
    if cat_cols and primary_metric:
        dim1 = cat_cols[0]
        grp1 = (
            filtered_df.groupby(dim1, dropna=False)[primary_metric]
            .sum()
            .reset_index()
            .sort_values(primary_metric, ascending=False)
            .head(10)
        )
        labels1 = [str(x) for x in grp1[dim1].tolist()]
        vals1 = [round(_safe_float(x), 2) for x in grp1[primary_metric].tolist()]

        widgets.append({
            "id": "primary_ranked_bar",
            "title": f"Top {_pretty_label(dim1)} by {_pretty_label(primary_metric)}",
            "subtitle": "Click any bar to cross-filter the entire dashboard",
            "span": "half",
            "dimension": dim1,
            "metric": primary_metric,
            "chart": {
                "data": [{"type": "bar", "x": labels1, "y": vals1, "texttemplate": "%{y:.3s}", "textposition": "outside"}],
                "layout": {"xaxis": {"title": _pretty_label(dim1)}, "yaxis": {"title": _pretty_label(primary_metric)}},
            },
        })

        widgets.append({
            "id": "primary_share_donut",
            "title": f"{_pretty_label(primary_metric)} Share by {_pretty_label(dim1)}",
            "subtitle": "Click any slice to filter dashboard by segment",
            "span": "half",
            "dimension": dim1,
            "metric": primary_metric,
            "chart": {
                "data": [{"type": "pie", "labels": labels1, "values": vals1, "hole": 0.48, "textinfo": "percent+label"}],
                "layout": {"showlegend": True},
            },
        })

        # 3. Pareto 80/20 Concentration Chart
        total_v1 = sum(vals1)
        if len(vals1) >= 3 and total_v1 > 0:
            cum_pct = np.cumsum(vals1) / total_v1 * 100
            widgets.append({
                "id": "pareto_concentration",
                "title": f"Pareto (80/20) Concentration — {_pretty_label(dim1)}",
                "subtitle": "Cumulative contribution % across top segments",
                "span": "half",
                "dimension": dim1,
                "metric": primary_metric,
                "chart": {
                    "data": [
                        {"type": "bar", "name": _pretty_label(primary_metric), "x": labels1, "y": vals1},
                        {
                            "type": "scatter",
                            "mode": "lines+markers",
                            "name": "Cumulative %",
                            "x": labels1,
                            "y": [round(_safe_float(p), 1) for p in cum_pct],
                            "yaxis": "y2",
                            "line": {"color": "#E76F51", "width": 2.5},
                        },
                    ],
                    "layout": {
                        "yaxis": {"title": _pretty_label(primary_metric)},
                        "yaxis2": {"title": "Cumulative %", "overlaying": "y", "side": "right", "range": [0, 105]},
                    },
                },
            })

    # 4. Secondary Dimension Breakdown
    if len(cat_cols) > 1 and primary_metric:
        dim2 = cat_cols[1]
        grp2 = (
            filtered_df.groupby(dim2, dropna=False)[primary_metric]
            .sum()
            .reset_index()
            .sort_values(primary_metric, ascending=False)
            .head(10)
        )
        widgets.append({
            "id": "secondary_dim_bar",
            "title": f"{_pretty_label(primary_metric)} by {_pretty_label(dim2)}",
            "subtitle": f"Click any {_pretty_label(dim2)} bar to slice dashboard",
            "span": "half",
            "dimension": dim2,
            "metric": primary_metric,
            "chart": {
                "data": [
                    {
                        "type": "bar",
                        "x": [str(x) for x in grp2[dim2].tolist()],
                        "y": [round(_safe_float(v), 2) for v in grp2[primary_metric].tolist()],
                        "texttemplate": "%{y:.3s}",
                        "textposition": "outside",
                    }
                ],
                "layout": {"xaxis": {"title": _pretty_label(dim2)}, "yaxis": {"title": _pretty_label(primary_metric)}},
            },
        })

    # 5. Distribution Histogram with Mean Reference Line
    if primary_metric:
        sample_vals = [_safe_float(v) for v in filtered_df[primary_metric].dropna().tolist()[:2000]]
        if sample_vals:
            mean_v = _safe_float(np.mean(sample_vals))
            widgets.append({
                "id": "metric_distribution",
                "title": f"{_pretty_label(primary_metric)} Distribution",
                "subtitle": f"Transaction spread with mean line ({mean_v:,.2f})",
                "span": "half",
                "dimension": primary_metric,
                "metric": primary_metric,
                "chart": {
                    "data": [{"type": "histogram", "x": sample_vals, "nbinsx": 24, "marker": {"color": "#2A9D8F"}}],
                    "layout": {
                        "bargap": 0.08,
                        "xaxis": {"title": _pretty_label(primary_metric)},
                        "yaxis": {"title": "Frequency"},
                        "shapes": [
                            {
                                "type": "line",
                                "x0": mean_v,
                                "x1": mean_v,
                                "y0": 0,
                                "y1": 1,
                                "yref": "paper",
                                "line": {"color": "#E76F51", "width": 2, "dash": "dash"},
                            }
                        ],
                    },
                },
            })

    # Aggregated Matrix Table rows for Data Matrix view
    matrix_rows: List[Dict[str, Any]] = []
    if cat_cols and ranked_metrics:
        agg_cols = ranked_metrics[:4]
        mat_df = (
            filtered_df.groupby(cat_cols[0], dropna=False)[agg_cols]
            .sum()
            .reset_index()
            .sort_values(agg_cols[0], ascending=False)
            .head(25)
        )
        for _, row in mat_df.iterrows():
            entry: Dict[str, Any] = {cat_cols[0]: str(row[cat_cols[0]])}
            for mc in agg_cols:
                entry[mc] = round(_safe_float(row[mc]), 2)
            matrix_rows.append(entry)

    return {
        "enabled": True,
        "title": "Interactive BI Dashboard",
        "active_focus": active_focus,
        "primary_metric": primary_metric,
        "available_metrics": [{"column": m, "label": _pretty_label(m)} for m in ranked_metrics],
        "slicers": slicers,
        "active_filters": applied_filters,
        "date_range": date_range,
        "granularity": granularity,
        "kpis": kpis or overview.get("kpis", []),
        "widgets": widgets,
        "matrix_rows": matrix_rows,
        "row_count": int(len(filtered_df)),
        "total_rows": int(len(df)),
    }


def dashboard_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    dashboard = build_dynamic_dashboard(
        parquet_path=state["parquet_path"],
        active_focus=state.get("active_focus"),
        filters=state.get("dashboard_filters"),
        selected_metric=state.get("dashboard_metric"),
    )
    charts = [w["chart"] for w in dashboard.get("widgets", []) if w.get("chart")]
    rows = dashboard.get("kpis", [])

    steps = list(state.get("execution_steps") or [])
    steps.append({
        "step": "Dynamic Dashboard Agent",
        "status": "completed",
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "detail": (
            f"Built {len(dashboard.get('widgets', []))} interactive BI widgets & "
            f"{len(dashboard.get('slicers', []))} live slicers ({dashboard.get('row_count', 0):,}/{dashboard.get('total_rows', 0):,} rows)"
        ),
    })

    return {
        "dashboard": dashboard,
        "overview_data": {
            "kpis": dashboard.get("kpis", []),
            "top_performers": [],
        },
        "query_results": {
            "success": True,
            "columns": list(rows[0].keys()) if rows else [],
            "rows": rows,
        },
        "charts": charts,
        "execution_steps": steps,
    }