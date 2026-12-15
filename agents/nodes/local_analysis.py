import re

from sqlglot import exp


_PRODUCT_RANKING = re.compile(
    r"(?:please )?(?:(?:show|tell|give)(?: me)? (?:the )?)?"
    r"(?:top (?P<limit>[1-9][0-9]?) (?:among (?:my|our|the) )?products?|"
    r"(?:which is (?:the )?)?best product|which product is (?:the )?best)"
    r"(?: (?:from|in) (?:this|the|my) dataset)?(?: by (?:total )?(?:sales|revenue))?"
)
_TOTAL_SALES = re.compile(r"(?:(?:show(?: me)?|what (?:are|were)) (?:the )?)?total (?:sales|revenue)(?: (?:in|for) this dataset)?")
_ROW_COUNT = re.compile(r"(?:row count|how many rows(?: are there)?)(?: (?:in|for) (?:this|the) dataset)?")
_DEMOGRAPHICS = re.compile(
    r"(?:(?:can we (?:delve deeper into|look at)|show(?: me)?|analy[sz]e|break down) (?:the )?)?"
    r"customer demographics(?: (?:purchasing|buying|for|of) (?:these|those|the same) products)?"
    r"(?: by (?:customer )?segment)?(?: to tailor (?:our )?marketing(?: more effectively)?)?",
    re.I,
)
_PREVIOUS_PRODUCTS = re.compile(r"\b(?:these|those|the same) products\b", re.I)
_PRODUCT_FIELDS = ("productname", "product", "itemname", "item", "productid", "sku")


def _field_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def previous_product_group(rows: list[dict]) -> dict:
    """Keep the product field and labels from the previous verified result."""
    if not rows:
        return {}
    fields = {_field_key(name): name for name in rows[0]}
    key = next((key for key in _PRODUCT_FIELDS if key in fields), None)
    if key is None:
        return {}
    field = fields[key]
    return {"field": key, "labels": list(dict.fromkeys(str(row[field]) for row in rows if row.get(field) is not None))}


def _analysis_fields(columns: list) -> tuple[dict, dict]:
    numeric_fields = {}
    label_fields = {}
    for column in columns:
        if not isinstance(column, dict) or column.get("is_pii") or not column.get("name"):
            continue
        name = str(column["name"])
        identifier = exp.to_identifier(name, quoted=True).sql(dialect="duckdb")
        fields = numeric_fields if column.get("kind") == "numeric" else label_fields
        fields[_field_key(name)] = identifier
    return numeric_fields, label_fields


def plan_customer_segments(question: str, columns: list, previous_products: dict) -> tuple[str | None, str] | None:
    if not _DEMOGRAPHICS.fullmatch(" ".join(question.split()).rstrip("?!. ")):
        return None
    numeric_fields, label_fields = _analysis_fields(columns)
    segment = label_fields.get("customersegment") or label_fields.get("segment")
    sales = next((numeric_fields[key] for key in ("sales", "totalsales", "revenue", "totalrevenue") if key in numeric_fields), None)
    if not segment or not sales:
        return None

    filters = [f"{segment} IS NOT NULL"]
    scope = "across the dataset"
    if _PREVIOUS_PRODUCTS.search(question):
        previous_field = previous_products.get("field")
        product = label_fields.get(previous_field)
        if previous_field == "product":
            product = next((label_fields[key] for key in _PRODUCT_FIELDS if key in label_fields), None)
        products = previous_products.get("labels")
        if not product or not products:
            return None, "Which products should I compare? Run a product ranking first, then ask for the demographics of those products."
        quoted_labels = ", ".join(exp.Literal.string(value).sql(dialect="duckdb") for value in products)
        filters.append(f"CAST({product} AS VARCHAR) IN ({quoted_labels})")
        scope = "for the products in your previous result"

    sql = (
        f"SELECT {segment} AS customer_segment, COUNT(*) AS sales_rows, "
        f"ROUND(SUM({sales}), 2) AS total_sales, ROUND(AVG({sales}), 2) AS average_sales_per_row FROM dataset "
        f"WHERE {' AND '.join(filters)} GROUP BY {segment} ORDER BY total_sales DESC NULLS LAST, customer_segment"
    )
    summary = f"The comparison covers sales {scope}. Each row counted is a sales record."
    demographic_fields = {"age", "agegroup", "gender", "sex", "income", "incomegroup"}
    if demographic_fields.isdisjoint(label_fields.keys() | numeric_fields.keys()):
        summary += " The workbook has customer segments, with no age, gender, or income fields."
    return sql, summary


def plan_local_analysis(question: str, columns: list, active_focus: str | None) -> str | None:
    """Build a fixed SELECT for supported unfiltered questions using known schema fields."""
    if active_focus:
        return None

    prompt = " ".join(question.casefold().split()).rstrip("?!. ")
    if _ROW_COUNT.fullmatch(prompt):
        return "SELECT COUNT(*) AS row_count FROM dataset"

    ranking = _PRODUCT_RANKING.fullmatch(prompt)
    if not ranking and not _TOTAL_SALES.fullmatch(prompt):
        return None

    numeric_fields, label_fields = _analysis_fields(columns)

    sales = next((numeric_fields[key] for key in ("sales", "totalsales", "revenue", "totalrevenue") if key in numeric_fields), None)
    if not sales:
        return None
    if not ranking:
        return f"SELECT SUM({sales}) AS total_sales FROM dataset"

    product = next((label_fields[key] for key in _PRODUCT_FIELDS if key in label_fields), None)
    if not product:
        return None

    limit = int(ranking.group("limit") or 1)
    return (
        f"SELECT {product} AS product, SUM({sales}) AS total_sales FROM dataset "
        f"WHERE {product} IS NOT NULL AND {sales} IS NOT NULL GROUP BY {product} "
        f"ORDER BY total_sales DESC, product ASC LIMIT {limit}"
    )


def _display_amount(value) -> str:
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value) if value is not None else "unavailable"


def summarize_local_analysis(rows: list[dict], scope: str | None) -> dict:
    narrative = {"executive_summary": "", "key_insights": [], "recommendations": [], "follow_up_questions": []}
    if not rows:
        narrative["executive_summary"] = "No rows matched this request. Check the product selection or review which segments are populated in the dataset."
        return narrative

    first = rows[0]
    if "customer_segment" in first:
        if first["total_sales"] is None:
            narrative["executive_summary"] = f"Customer segments are available for this comparison, and the matching sales amounts are missing. {scope or ''}".strip()
            return narrative
        narrative["executive_summary"] = (
            f"## Sales by customer segment\n{first['customer_segment']} had the highest recorded sales in this breakdown, at **{_display_amount(first['total_sales'])}** "
            f"across {_display_amount(first['sales_rows'])} sales records. {scope or ''}"
        ).strip()
        averages = [row for row in rows if row["average_sales_per_row"] is not None]
        if averages:
            highest_average = max(averages, key=lambda row: row["average_sales_per_row"])
            narrative["executive_summary"] += (
                f"\n\n## What this means\n{highest_average['customer_segment']} had the highest average sales per record "
                f"at **{_display_amount(highest_average['average_sales_per_row'])}**. "
                "Use total sales to assess current commercial scale and average sales per record to compare transaction mix. "
                "Channel conversion, customer acquisition cost, and gross margin would help establish where additional marketing spend is worthwhile."
            )
        narrative["key_insights"] = [
            f"{row['customer_segment']}: {_display_amount(row['total_sales'])} total sales across "
            f"{_display_amount(row['sales_rows'])} sales records, with {_display_amount(row['average_sales_per_row'])} average sales per record."
            for row in rows[:5]
        ]
        narrative["recommendations"] = [
            f"Have marketing test a tailored message for {first['customer_segment']}, the segment leading on recorded sales. "
            "Keep a comparison group and measure incremental conversion and contribution margin before increasing spend.",
            "Have sales operations and finance review product mix, discounts, and unit costs by segment. Use those measures to decide whether a high sales total also represents a profitable growth opportunity.",
        ]
    elif "product" in first:
        following = ", ".join(f"{row['product']} ({_display_amount(row['total_sales'])})" for row in rows[1:5])
        lead = f"{first['product']} led the requested ranking with **{_display_amount(first['total_sales'])}** in total recorded sales."
        if following:
            lead += f" Next in sales order were {following}."
        narrative["executive_summary"] = (
            f"## Products ranked by sales\n{lead}\n\n## What to review\n"
            "Use this ranking to identify products worth reviewing for stock availability and promotion. Gross margin, returns, "
            "inventory coverage, and supplier lead times help determine which products merit additional investment."
        )
        narrative["key_insights"] = [f"{row['product']}: {_display_amount(row['total_sales'])} in total recorded sales." for row in rows[:5]]
        narrative["recommendations"] = [
            f"Have the merchandising team review stock availability and lead times for {first['product']}. Check days of inventory cover and recent stockouts before increasing purchase orders.",
            "Have finance compare gross margin after discounts and returns across the ranked products. Prioritize promotional budget using contribution margin and available stock alongside recorded sales.",
        ]
    elif "row_count" in first:
        narrative["executive_summary"] = f"The active dataset contains **{_display_amount(first['row_count'])} rows**. This is a count of records in the uploaded file."
    elif first["total_sales"] is None:
        narrative["executive_summary"] = "Total sales are unavailable because the sales column has no recorded values in the active dataset."
    else:
        narrative["executive_summary"] = (
            f"## Total sales\nThe active dataset contains **{_display_amount(first['total_sales'])}** in total recorded sales. "
            "This is the sum of the available sales values across the uploaded file.\n\n## How to use this figure\n"
            "Use it as a baseline for the file's coverage. A comparable prior period is needed to assess growth, and cost data is needed to assess profitability."
        )
        narrative["recommendations"] = [
            "Have finance reconcile the total with the sales ledger and confirm how discounts, refunds, and taxes are recorded before using it for management reporting.",
        ]
    return narrative
