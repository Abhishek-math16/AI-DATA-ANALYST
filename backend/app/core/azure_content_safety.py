import os
from urllib.parse import urlsplit

import httpx


_CATEGORIES = ("Hate", "Sexual", "SelfHarm", "Violence")
_MAX_TEXT_LENGTH = 10_000


def moderate_text(text: str) -> dict:
    endpoint = os.getenv("AZURE_CONTENT_SAFETY_ENDPOINT", "").strip()
    key = os.getenv("AZURE_CONTENT_SAFETY_KEY", "").strip()
    if not endpoint and not key:
        return {"status": "NOT_EVALUATED", "result": "Azure AI Content Safety is not configured."}

    try:
        url = urlsplit(endpoint)
        if (
            url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment or not key
        ):
            raise ValueError("Invalid Content Safety configuration")
    except ValueError:
        return {"status": "ERROR", "result": "Azure AI Content Safety requires an HTTPS resource endpoint and a key."}

    threshold_setting = os.getenv("AZURE_CONTENT_SAFETY_THRESHOLD", "4").strip()
    if threshold_setting not in {"2", "4", "6"}:
        return {"status": "ERROR", "result": "Azure AI Content Safety threshold must be 2, 4, or 6."}
    threshold = int(threshold_setting)

    if not text.strip():
        return {"status": "NOT_APPLICABLE", "result": "There was no text to screen."}
    if len(text) > _MAX_TEXT_LENGTH:
        return {"status": "ERROR", "result": "Text exceeds Azure AI Content Safety's 10,000-character limit."}

    try:
        response = httpx.post(
            f"{endpoint.rstrip('/')}/contentsafety/text:analyze",
            params={"api-version": "2024-09-01"},
            headers={"Ocp-Apim-Subscription-Key": key},
            json={"text": text, "categories": list(_CATEGORIES), "outputType": "FourSeverityLevels"},
            timeout=5.0,
        )
        response.raise_for_status()
        scores = {
            item["category"]: item["severity"]
            for item in response.json()["categoriesAnalysis"]
            if item["category"] in _CATEGORIES
        }
        if scores.keys() != set(_CATEGORIES) or any(
            type(score) is not int or score not in (0, 2, 4, 6) for score in scores.values()
        ):
            raise ValueError("Invalid category scores")
    except httpx.HTTPStatusError as exc:
        return {"status": "ERROR", "result": f"Azure AI Content Safety returned HTTP {exc.response.status_code}."}
    except httpx.TimeoutException:
        return {"status": "ERROR", "result": "The Azure AI Content Safety request timed out."}
    except httpx.RequestError:
        return {"status": "ERROR", "result": "The backend could not connect to Azure AI Content Safety."}
    except (ValueError, KeyError, TypeError):
        return {"status": "ERROR", "result": "Azure AI Content Safety returned invalid category scores."}

    flagged = [f"{category} ({scores[category]})" for category in _CATEGORIES if scores[category] >= threshold]
    return {
        "status": "BLOCKED" if flagged else "PASSED",
        "result": f"At or above severity {threshold}: {', '.join(flagged)}." if flagged
        else f"All four categories scored below severity {threshold}.",
        "severity_scores": scores,
        "threshold": threshold,
    }
