from typing import Any, Dict, List, Tuple

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.dialects.duckdb import DuckDB
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokens import TokenType
import re


_SQL_SYNTAX_ERROR = "The query could not be parsed as DuckDB SQL."


class _GeneratedSQLTokenizer(DuckDB.Tokenizer):
    IDENTIFIERS = ['"', '`']


def normalize_generated_sql(sql: str) -> str:
    cleaned = (sql or "").strip()
    fenced = re.fullmatch(r"```(?:sql|duckdb)?\s*(.*?)\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()
    cleaned = cleaned.rstrip(";").strip()
    if '`' not in cleaned:
        return cleaned
    try:
        tokens = _GeneratedSQLTokenizer().tokenize(cleaned)
    except TokenError:
        return cleaned

    for token in reversed(tokens):
        if token.token_type == TokenType.IDENTIFIER and cleaned[token.start] == '`':
            identifier = exp.to_identifier(token.text, quoted=True).sql(dialect="duckdb")
            cleaned = cleaned[:token.start] + identifier + cleaned[token.end + 1:]
    return cleaned


FORBIDDEN_EXPRESSIONS = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Copy,
    exp.Pragma,
)

# G09: Block DuckDB file-read, network, or secret-inspection functions
FORBIDDEN_FUNCTIONS = {
    "read_parquet",
    "read_csv",
    "read_csv_auto",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "getenv",
    "duckdb_secrets",
    "duckdb_extensions",
    "http_get",
    "parquet_scan",
    "csv_scan",
}


def validate_sql_guardrail(sql: str) -> Tuple[bool, str]:
    """G08 + G09: Enforces a single read-only SELECT against ONLY the `dataset` view."""
    try:
        parsed = sqlglot.parse(sql, read="duckdb")
        if not parsed or len(parsed) != 1:
            return False, "Guardrail (G08): Only a single SELECT statement is allowed."

        statement = parsed[0]
        if not isinstance(statement, exp.Select):
            return False, "Guardrail (G08): Blocked non-SELECT statement."

        for forbidden in FORBIDDEN_EXPRESSIONS:
            if statement.find(forbidden):
                return False, f"Guardrail (G08): Blocked forbidden SQL operation: {forbidden.__name__}"

        # G09: Ensure only `dataset` (or CTE aliases defined in the query) are queried
        cte_names = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
        for table in statement.find_all(exp.Table):
            t_name = (table.name or "").lower()
            if t_name and t_name != "dataset" and t_name not in cte_names:
                return False, f"Guardrail (G09): Unauthorized table reference '{table.name}'."

        # G09: Block file/network/system functions
        for fn in statement.find_all(exp.Anonymous, exp.Func):
            fn_name = (getattr(fn, "name", "") or fn.sql_name() or "").lower()
            if fn_name in FORBIDDEN_FUNCTIONS or fn_name.startswith("pragma_"):
                return False, f"Guardrail (G09): Blocked unsafe DuckDB function '{fn_name}'."

        return True, "OK"
    except (ParseError, TokenError):
        return False, _SQL_SYNTAX_ERROR


def execute_duckdb_query(parquet_path: str, sql: str, max_rows: int = 200) -> Dict[str, Any]:
    """G10: Executes validated SQL inside a memory- and thread-sandboxed DuckDB instance."""
    is_valid, reason = validate_sql_guardrail(sql)
    if not is_valid:
        return {"success": False, "error": reason, "columns": [], "rows": [], "guardrail_blocked": reason != _SQL_SYNTAX_ERROR}

    con = duckdb.connect(database=":memory:")
    try:
        # G10: Resource limits
        con.execute("SET memory_limit='512MB'")
        con.execute("SET threads=2")

        safe_path = parquet_path.replace("\\", "/")
        con.execute(f"CREATE VIEW dataset AS SELECT * FROM read_parquet('{safe_path}')")

        result = con.execute(sql)
        columns = [desc[0] for desc in result.description]
        raw_rows = result.fetchmany(max_rows)

        rows: List[Dict[str, Any]] = []
        for r in raw_rows:
            row_dict = {}
            for col, val in zip(columns, r):
                row_dict[col] = val if isinstance(val, (int, float, str, bool, type(None))) else str(val)
            rows.append(row_dict)

        return {"success": True, "error": None, "columns": columns, "rows": rows, "guardrail_blocked": False}
    except (duckdb.BinderException, duckdb.CatalogException):
        return {"success": False, "error": "The query referenced an unavailable column, table, or function.", "columns": [], "rows": [], "guardrail_blocked": False}
    except duckdb.Error:
        return {"success": False, "error": "DuckDB could not execute the query.", "columns": [], "rows": [], "guardrail_blocked": False}
    finally:
        con.close()
