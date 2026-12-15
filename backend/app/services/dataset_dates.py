import pandas as pd


def slash_date_order(day_first_rows: int, month_first_rows: int) -> str | None:
    if day_first_rows and not month_first_rows:
        return "day_first"
    if month_first_rows and not day_first_rows:
        return "month_first"
    return None


def normalize_business_dates(values: pd.Series) -> pd.Series:
    """Read ISO dates and slash dates. Resolve ambiguous slash dates only from consistent column evidence."""
    if pd.api.types.is_datetime64_any_dtype(values.dtype):
        return values.dt.tz_localize(None) if values.dt.tz is not None else values

    text = values.astype("string").str.strip()
    iso_values = text.where(text.str.match(r"^\d{4}[-/]")).str.replace("/", "-", regex=False)
    iso = pd.to_datetime(iso_values, errors="coerce", format="ISO8601")
    day_first = pd.to_datetime(text, errors="coerce", format="%d/%m/%Y")
    month_first = pd.to_datetime(text, errors="coerce", format="%m/%d/%Y")
    order = slash_date_order(int((day_first.notna() & month_first.isna()).sum()), int((month_first.notna() & day_first.isna()).sum()))
    if order == "day_first":
        slash = day_first.fillna(month_first)
    elif order == "month_first":
        slash = month_first.fillna(day_first)
    else:
        slash = day_first.fillna(month_first).where(day_first.isna() | month_first.isna() | (day_first == month_first))
    return iso.fillna(slash)


def date_candidates_sql(column: str) -> tuple[str, str, str]:
    """Return date expressions for a schema-derived, quoted DuckDB column identifier."""
    text = f"TRIM(CAST({column} AS VARCHAR))"
    return (
        f"CASE WHEN REGEXP_MATCHES({text}, '^[0-9]{{4}}[-/]') THEN TRY_CAST({text} AS DATE) END",
        f"CAST(TRY_STRPTIME({text}, '%d/%m/%Y') AS DATE)",
        f"CAST(TRY_STRPTIME({text}, '%m/%d/%Y') AS DATE)",
    )


def choose_date_sql(iso: str, day_first: str, month_first: str, preferred: str = "NULL") -> str:
    return (
        f"COALESCE({iso}, CASE WHEN {day_first} IS NULL THEN {month_first} "
        f"WHEN {month_first} IS NULL OR {day_first} = {month_first} THEN {day_first} ELSE {preferred} END)"
    )
