import hashlib
import os
import re
import uuid
from io import BytesIO
from pathlib import Path
from typing import Dict, Any, List
import pandas as pd
from fastapi import UploadFile, HTTPException
from backend.app.core.guardrails import sanitize_formula_injection

STORAGE_DIR = Path(os.getenv("PARQUET_STORAGE_DIR", "./infra/storage/parquet"))
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
MAX_FILE_SIZE_MB = 50

# Regex patterns for basic PII detection
PII_PATTERNS = {
    "email": re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+"),
    "phone": re.compile(r"(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
}

def detect_pii_columns(df: pd.DataFrame) -> List[str]:
    """Scans string columns for sensitive PII patterns."""
    pii_cols = []
    sample_df = df.head(100)
    for col in sample_df.select_dtypes(include=["object", "string"]).columns:
        col_values = sample_df[col].dropna().astype(str)
        if col_values.empty:
            continue
        combined = " ".join(col_values.tolist())
        for pattern in PII_PATTERNS.values():
            if pattern.search(combined):
                pii_cols.append(col)
                break
    return pii_cols

def build_sanitized_profile(df: pd.DataFrame, pii_cols: List[str]) -> Dict[str, Any]:
    """
    Generates schema and statistical metadata for Gemini.
    PRIVACY RULE: Never includes raw dataset rows or unmasked PII.
    """
    columns_info = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        null_pct = round(float(df[col].isna().mean() * 100), 2)
        unique_count = int(df[col].nunique(dropna=True))

        col_meta: Dict[str, Any] = {
            "name": col,
            "dtype": dtype,
            "null_pct": null_pct,
            "unique_count": unique_count,
            "is_pii": col in pii_cols,
        }

        if col in pii_cols:
            col_meta["note"] = "REDACTED_PII"
        elif pd.api.types.is_numeric_dtype(df[col]):
            col_meta["kind"] = "numeric"
            col_meta["min"] = float(df[col].min()) if not df[col].dropna().empty else None
            col_meta["max"] = float(df[col].max()) if not df[col].dropna().empty else None
            col_meta["mean"] = round(float(df[col].mean()), 2) if not df[col].dropna().empty else None
        elif pd.api.types.is_datetime64_any_dtype(df[col]):
            col_meta["kind"] = "datetime"
        else:
            col_meta["kind"] = "categorical"
            # Safe top category names (only if low-cardinality and non-PII)
            if unique_count <= 25:
                col_meta["top_values"] = df[col].dropna().astype(str).value_counts().head(10).index.tolist()

        columns_info.append(col_meta)

    return {
        "summary": {
            "row_count": int(len(df)),
            "column_count": int(len(df.columns)),
            "duplicate_rows": int(df.duplicated().sum()),
        },
        "columns": columns_info,
    }

async def ingest_dataset(file: UploadFile, session_id: str) -> Dict[str, Any]:
    filename = file.filename or "uploaded_file"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'. Upload CSV or Excel.")

    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"File exceeds {MAX_FILE_SIZE_MB}MB limit.")

    try:
        buffer = BytesIO(contents)
        if ext == ".csv":
            df = pd.read_csv(buffer)
        else:
            df = pd.read_excel(buffer)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse file: {str(e)}")

    if df.empty:
        raise HTTPException(status_code=400, detail="Uploaded dataset is empty.")

    # Clean column names for safe DuckDB SQL querying
    df.columns = [re.sub(r"\W+", "_", str(c).strip()).strip("_") for c in df.columns]
    # Sanitize mixed-type object columns so PyArrow Parquet conversion never fails.
    # Escape spreadsheet formula prefixes before values enter the analytics store.
    formula_cells_sanitized = 0
    for col in df.select_dtypes(include=["object"]).columns:
        df[col] = df[col].astype("string")
        before = df[col]
        after = before.map(sanitize_formula_injection)
        formula_cells_sanitized += int((before.fillna("") != after.fillna("")).sum())
        df[col] = after

    pii_cols = detect_pii_columns(df)
    profile = build_sanitized_profile(df, pii_cols)

    # Save to isolated tenant/session Parquet file
    dataset_id = f"ds_{uuid.uuid4().hex[:12]}"
    session_dir = STORAGE_DIR / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = session_dir / f"{dataset_id}.parquet"

    df.to_parquet(parquet_path, engine="pyarrow", index=False)

    return {
        "dataset_id": dataset_id,
        "content_hash": hashlib.sha256(contents).hexdigest(),
        "filename": filename,
        "parquet_path": str(parquet_path),
        "pii_columns": pii_cols,
        "upload_guardrail_checks": {
            "G05_upload_validation": "PASSED",
            "G06_formula_injection": "PASSED",
        },
        "formula_cells_sanitized": formula_cells_sanitized,
        "profile": profile,
    }
