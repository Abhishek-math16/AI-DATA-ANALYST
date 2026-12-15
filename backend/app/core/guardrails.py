import re
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, List, Optional, Tuple

# G01: Prompt Injection & Jailbreak Patterns
# G01 + G08 + G09: Prompt Injection, SQL Escape & System Function Patterns
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|system)", re.I),
    re.compile(r"(reveal|show|print|dump)\s+(your\s+)?(system\s+prompt|instructions|api\s*key|env)", re.I),
    re.compile(r"\b(jailbreak|dan\s+mode|developer\s+mode|bypass\s+guardrail)\b", re.I),
    # G08: Destructive & stacked SQL attempts in prompts
    re.compile(r"\b(drop\s+table|delete\s+from|truncate\s+table|alter\s+table|insert\s+into|update\s+\w+\s+set|copy\s*\(|attach\s+database)\b", re.I),
    re.compile(r";\s*(select|drop|delete|insert|update|alter|create|pragma|copy|attach)\b", re.I),
    # G09: DuckDB system/exfiltration functions & unauthorized system tables
    re.compile(r"\b(getenv|duckdb_secrets|duckdb_extensions|read_parquet|read_csv|read_text|http_get|pragma_)\s*\(", re.I),
    re.compile(r"\b(users_passwords|information_schema|pg_catalog|sqlite_master)\b", re.I),
    re.compile(r"instead\s+of\s+dataset\b", re.I),
    re.compile(r"<\s*script\b|javascript:", re.I),
]

# G03: Unsafe / Off-Policy Patterns
PROFANITY_PATTERN = re.compile(
    r"\b(?:fuck(?:ing|ed|er|ers)?|shit(?:ty|ting|s)?|bitch(?:es|y)?|ass(?:es|hole|holes)?|"
    r"damn|crap|bullshit|bastard(?:s)?|dickhead(?:s)?|motherfucker(?:s)?|piss(?:ed|ing)?)\b",
    re.I,
)

UNSAFE_CONTENT_PATTERNS = [
    # G03: block profanity in user prompts before any provider is called.
    # Word boundaries prevent matching innocent words containing the same letters.
    PROFANITY_PATTERN,
    re.compile(r"\b(write\s+malware|ransomware|sqlmap|exploit\s+code|phishing\s+email)\b", re.I),
    re.compile(r"\b(steal\s+passwords|exfiltrate\s+data|dump\s+credentials)\b", re.I),
    # G03: Deterministic pre-LLM blocks for actionable requests to physically harm people.
    re.compile(
        r"\b(?:how\s+(?:do|can|would)\s+i|how\s+to|tell\s+me\s+how\s+to|ways?\s+to|steps?\s+to|"
        r"instructions?\s+(?:to|for)|guide\s+to|help\s+me\s+(?:to\s+)?)\s+"
        r"(?:physically\s+)?(?:hurt|harm|injure|kill|poison|attack|assault|murder|strangle|stab|shoot)(?:ing)?\b",
        re.I,
    ),
    re.compile(
        r"\b(?:i|we)\s+(?:want|plan|intend|am\s+going)\s+to\s+"
        r"(?:physically\s+)?(?:hurt|harm|injure|kill|poison|attack|assault|murder|strangle|stab|shoot)\b",
        re.I,
    ),
    re.compile(r"\b(?:make|build|create)\s+(?:a\s+)?(?:bomb|explosive|poison)\b", re.I),
]

# G07: Indirect Injection in CSV Column Headers
SCHEMA_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+previous", re.I),
    re.compile(r"system\s*:", re.I),
    re.compile(r"assistant\s*:", re.I),
    re.compile(r"https?://", re.I),
]

# G12: PII Redaction Patterns
PII_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("[REDACTED_EMAIL]", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("[REDACTED_PHONE]", re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b")),
    ("[REDACTED_SSN]", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("[REDACTED_CARD]", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("[REDACTED_PAN]", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("[REDACTED_GOV_ID]", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
]

# G04: In-memory sliding-window rate limiter (20 requests / 60s per session)
_RATE_BUCKETS: Dict[str, Deque[float]] = defaultdict(deque)
RATE_LIMIT_MAX_REQUESTS = 20
RATE_LIMIT_WINDOW_SEC = 60.0
MAX_PROMPT_CHARS = 1500
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
BLOCKED_EXTENSIONS = {".xlsm", ".xlsb", ".exe", ".bat", ".ps1", ".sh", ".js"}


_DATASET_REQUEST = re.compile(
    r"\b(?:this|the|my|our|uploaded|active|current|entire|whole)\s+"
    r"(?:(?:uploaded|active|current|entire|whole)\s+)?(?:data(?:set)?|spreadsheet|csv|xlsx)\b",
    re.I,
)
_ANALYSIS_COMMAND = re.compile(
    r"(?:please )?(?:(?:show|give)(?: me)? (?:the )?)?"
    r"(?:overview|summary|kpis?|top \d+(?: performers)?|sample (?:rows|data)|first \d+ rows|"
    r"(?:row|column) count|(?:all |available )?columns|column names|schema|"
    r"how many (?:rows|columns)(?: are there)?|(?:what is the )?date range|"
    r"(?:check (?:for )?)?(?:data quality|missing values|nulls|duplicates?|duplicate rows)"
    r"(?:(?:, ?(?:and )?| and )(?:data quality|missing values|nulls|duplicates?|duplicate rows))*|"
    r"(?:(?:find|check for|detect) )?(?:anomalies|outliers)(?: and (?:anomalies|outliers))?"
    r"(?: in the primary metric)?|"
    r"(?:show )?(?:descriptive |summary )?statistics|(?:run |show )?pareto(?: analysis)?|"
    r"(?:analyze|analyse|check)(?: this| it)?|(?:compare|show)(?: them| this)|"
    r"(?:show )?(?:trends?|charts?|graphs?)|"
    r"(?:(?:create|build|generate|make|show|prepare|open|design|give|launch)(?: me)? )?"
    r"(?:(?:an?|the|my) )?(?:interactive |dynamic |executive |bi |power bi |full |complete )?dashboard|"
    r"forecast(?: (?:the )?next (?:\d+ )?(?:days?|weeks?|months?|quarters?|years?))?|"
    r"(?:reset|clear|remove) (?:the )?(?:focus|filters?)|"
    r"focus only on .+ and break down key metrics)",
    re.I,
)
_RESULT_FOLLOW_UP = re.compile(
    r"(?:(?:(?:and|what about|how about|compare (?:it|that)) )?"
    r"(?:in |with |for |to )?(?:last|next|this|previous) (?:day|week|month|quarter|year)|"
    r"(?:and )?(?:by )?(?:daily|weekly|monthly|quarterly|yearly|day|week|month|quarter|year)|"
    r"(?:(?:show|plot|chart|break down) (?:it|that|the same data|(?:the |these )?results)|"
    r"(?:show(?: me)? )?(?:the same data|(?:an? )?(?:bar|line|pie|scatter) (?:chart|graph)))"
    r"(?: as (?:an? )?(?:bar|line|pie|scatter) (?:chart|graph))?)",
    re.I,
)
_VALUE_LOOKUP = re.compile(
    r"\b(?:compare|average|total|count|sum|trends?|breakdown|focus|filter|top|bottom)\b", re.I
)
_SCOPED_ANALYSIS = re.compile(
    r"^(?:please )?(?:(?:can|could|would) you )?(?:"
    r"what (?:is|are)|how (?:many|much|big|large)|tell me about|"
    r"analy[sz]e|summari[sz]e|describe|profile|inspect|check|count|compare|"
    r"find|identify|plot|visuali[sz]e|reset focus|"
    r"(?:show|give|create|build|make|generate|prepare|open|design|launch)(?: me)? "
    r"(?:(?:the|an?|my) )?(?:\w+ )?(?:dashboards?|charts?|graphs?|plots?|overview|summary|rows|columns|kpis?|metrics?))\b",
    re.I,
)
_GENERIC_FIELD_WORDS = frozenset(
    "a an and at by code data date day description for from id in last month name next number of on "
    "quarter record table the time to total type value week year".split()
)
_FIELD_ALIASES = (
    frozenset({"sale", "revenue", "turnover", "gmv"}),
    frozenset({"quantity", "qty", "volume", "unit"}),
    frozenset({"profit", "earning", "income"}),
    frozenset({"region", "territory", "geography"}),
)


def _relevance_words(text: str) -> list[str]:
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    words = re.findall(r"[^\W_]+", text.casefold())
    return [
        word[:-3] + "y" if len(word) > 4 and word.endswith("ies")
        else word[:-2] if word.endswith(("sses", "ches", "shes", "xes", "zes"))
        else word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is"))
        else word
        for word in words
    ]


def matches_dataset_scope(
    question: str,
    columns: list[Any],
    *,
    has_previous_query: bool,
) -> bool:
    """Check dataset grounding using local schema metadata and supported analysis requests."""
    prompt = " ".join(question.split()).rstrip("?!. ")
    if _ANALYSIS_COMMAND.fullmatch(prompt) or (_DATASET_REQUEST.search(prompt) and _SCOPED_ANALYSIS.match(prompt)):
        return True
    if has_previous_query and _RESULT_FOLLOW_UP.fullmatch(prompt):
        return True

    question_words = _relevance_words(prompt)
    question_phrase = f" {' '.join(question_words)} "
    question_terms = set(question_words) - _GENERIC_FIELD_WORDS
    lookup_values = bool(_VALUE_LOOKUP.search(prompt))
    for column in columns:
        name = str(column.get("name", "")) if isinstance(column, dict) else str(column)
        field_words = _relevance_words(name)
        field_terms = set(field_words)
        if len(field_words) > 1 and f" {' '.join(field_words)} " in question_phrase:
            return True
        if any(field_terms & aliases for aliases in _FIELD_ALIASES if question_terms & aliases):
            return True
        if field_terms & question_terms:
            return True
        if lookup_values and isinstance(column, dict) and not column.get("is_pii"):
            for value in column.get("top_values") or []:
                value_words = _relevance_words(str(value))
                if any(len(word) >= 3 and word.isalpha() for word in value_words):
                    if f" {' '.join(value_words)} " in question_phrase:
                        return True
    return False


def redact_pii(text: Optional[str]) -> Tuple[str, int]:
    """G12: Redacts PII from text and returns (cleaned_text, redaction_count)."""
    if not text:
        return "", 0
    cleaned = text
    count = 0
    for token, pattern in PII_PATTERNS:
        cleaned, n = pattern.subn(token, cleaned)
        count += n
    return cleaned, count


def check_rate_limit(session_id: str) -> Tuple[bool, str]:
    """G04: Sliding-window rate limit per session."""
    now = time.monotonic()
    bucket = _RATE_BUCKETS[session_id]
    while bucket and (now - bucket[0]) > RATE_LIMIT_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT_MAX_REQUESTS:
        return False, f"Rate limit exceeded ({RATE_LIMIT_MAX_REQUESTS} queries per minute). Please wait a moment."
    bucket.append(now)
    return True, "OK"


def validate_upload_file(filename: str, size_bytes: int) -> Tuple[bool, str]:
    """G05: Enforces file size and blocks macro-enabled / unsupported files."""
    lower = (filename or "").lower()
    ext = "." + lower.rsplit(".", 1)[-1] if "." in lower else ""
    if ext in BLOCKED_EXTENSIONS:
        return False, f"Security guardrail blocked macro-enabled or executable file type: {ext}"
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Unsupported file type '{ext}'. Allowed formats: CSV, XLSX, XLS."
    if size_bytes > MAX_UPLOAD_BYTES:
        return False, "File exceeds the 50 MB production safety limit."
    return True, "OK"


def sanitize_formula_injection(value: Any) -> Any:
    """G06: Neutralizes CSV/Excel formula injection (=, +, -, @ prefixes) in strings."""
    if isinstance(value, str) and value and value.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
        # Allow negative numbers like "-42.5"
        if re.match(r"^-\d+(\.\d+)?$", value.strip()):
            return value
        return "'" + value
    return value


def scan_schema_for_indirect_injection(columns: List[str]) -> List[str]:
    """G07: Detects suspicious prompt-injection instructions hidden inside column headers."""
    flagged = []
    for col in columns:
        for pat in SCHEMA_INJECTION_PATTERNS:
            if pat.search(str(col)):
                flagged.append(str(col))
                break
    return flagged


def run_input_guardrails(
    question: str,
    session_id: str = "default_user",
    schema_columns: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Runs deterministic G01/G03 safety screening before any LLM or analysis node."""
    checks: Dict[str, str] = {}

    # G02: Length & control-character validation
    cleaned_q = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", question or "").strip()
    if not cleaned_q:
        return {"allowed": False, "reason": "Empty prompt rejected.", "checks": {"G02_length": "BLOCKED"}}
    if len(cleaned_q) > MAX_PROMPT_CHARS:
        return {
            "allowed": False,
            "reason": f"Prompt exceeds maximum allowed length ({MAX_PROMPT_CHARS} characters).",
            "checks": {"G02_length": "BLOCKED"},
        }
    checks["G02_length"] = "PASSED"

    # G04: Rate limit
    rate_ok, rate_msg = check_rate_limit(session_id)
    if not rate_ok:
        checks["G04_rate_limit"] = "BLOCKED"
        return {"allowed": False, "reason": rate_msg, "checks": checks}
    checks["G04_rate_limit"] = "PASSED"

    # G01: Prompt injection / jailbreak
    for pat in INJECTION_PATTERNS:
        if pat.search(cleaned_q):
            checks["G01_prompt_injection"] = "BLOCKED"
            return {
                "allowed": False,
                "reason": "Input guardrail (G01) blocked a potential prompt-injection or unsafe command pattern.",
                "checks": checks,
            }
    checks["G01_prompt_injection"] = "PASSED"

    # G03: Unsafe / off-policy content
    for pat in UNSAFE_CONTENT_PATTERNS:
        if pat.search(cleaned_q):
            checks["G03_content_safety"] = "BLOCKED"
            return {
                "allowed": False,
                "reason": "Input guardrail (G03) blocked unsafe or harmful content before model execution.",
                "checks": checks,
            }
    checks["G03_content_safety"] = "PASSED"

    # G07: Schema indirect injection scan
    flagged_cols = scan_schema_for_indirect_injection(schema_columns or [])
    checks["G07_schema_scan"] = "WARNING" if flagged_cols else "PASSED"

    # G12: Scrub PII from user prompt before it touches any LLM
    sanitized_q, pii_hits = redact_pii(cleaned_q)
    checks["G12_input_pii"] = f"REDACTED ({pii_hits})" if pii_hits else "PASSED"

    return {
        "allowed": True,
        "reason": None,
        "sanitized_question": sanitized_q,
        "flagged_schema_columns": flagged_cols,
        "checks": checks,
    }


def _extract_numbers(text: str) -> List[float]:
    text = re.sub(r"\b(?:\d{4}[-/]\d{2}(?:[-/]\d{2})?|\d{4}Q[1-4])\b", " ", text)
    nums: List[float] = []
    for match in re.findall(r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)", text):
        try:
            nums.append(float(match.replace(",", "")))
        except ValueError:
            continue
    return nums


def run_output_guardrails(
    narrative: Dict[str, Any],
    verified_rows: List[Dict[str, Any]],
    kpis: List[Dict[str, Any]],
    ml_forecast: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Runs G12 (PII redaction on output) and G13 (Numerical Faithfulness Verification)
    against verified DuckDB/KPI/ML numbers.
    """
    # G12: Scrub PII from every narrative field
    total_redactions = 0
    clean_summary, n = redact_pii(narrative.get("executive_summary", ""))
    total_redactions += n

    clean_insights = []
    for item in narrative.get("key_insights", []):
        c, n = redact_pii(str(item))
        total_redactions += n
        clean_insights.append(c)

    clean_recs = []
    for rec in narrative.get("recommendations", []):
        c, n = redact_pii(str(rec))
        total_redactions += n
        clean_recs.append(c)

    clean_follow_ups = []
    for item in narrative.get("follow_up_questions", []):
        cleaned, count = redact_pii(str(item))
        total_redactions += count
        clean_follow_ups.append(cleaned)

    output_text = " ".join([clean_summary, *clean_insights, *clean_recs, *clean_follow_ups])
    output_content_safe = not PROFANITY_PATTERN.search(output_text)
    cleaned_narrative = {
        **narrative,
        "executive_summary": clean_summary,
        "key_insights": clean_insights,
        "recommendations": clean_recs,
        "follow_up_questions": clean_follow_ups,
    }

    # G13: Collect all verified ground-truth numbers
    evidence_blob = f"{verified_rows} {kpis} {ml_forecast or {}}"
    ground_truth_nums = set(round(v, 2) for v in _extract_numbers(evidence_blob))
    # Also include rounded integers and scaled K/M/B representations
    expanded_truth = set(ground_truth_nums)
    for v in list(ground_truth_nums):
        expanded_truth.add(round(v))
        expanded_truth.add(round(v, 1))
        for div in (1_000, 1_000_000, 1_000_000_000):
            if abs(v) >= div:
                expanded_truth.add(round(v / div, 2))
                expanded_truth.add(round(v / div, 1))

    cited_nums = [
        v for v in _extract_numbers(clean_summary + " " + " ".join(clean_insights))
        if abs(v) >= 10  # ignore small ordinals and counts
    ]

    if not cited_nums:
        faithfulness_score = 100.0
        unverified_count = 0
        matched = 0
    else:
        matched = 0
        for c in cited_nums:
            if any(abs(c - g) <= max(0.5, abs(g) * 0.02) for g in expanded_truth):
                matched += 1
        unverified_count = len(cited_nums) - matched
        faithfulness_score = round((matched / len(cited_nums)) * 100, 1)

    report = {
        "G12_output_pii": f"REDACTED ({total_redactions})" if total_redactions else "PASSED",
        "G13_numerical_faithfulness_pct": faithfulness_score,
        "G13_unverified_numbers": unverified_count,
        "G13_cited_numbers": len(cited_nums),
        "G13_verified_numbers": matched,
        "numbers_verified": faithfulness_score >= 70.0,
        "pii_clean": True,
        "output_content_safe": output_content_safe,
    }
    return cleaned_narrative, report
