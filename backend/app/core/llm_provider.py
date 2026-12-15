import json
import os
import re
import time
from typing import Any, List, Optional, Tuple

import httpx
from dotenv import load_dotenv

from backend.app.core.observability import estimate_tokens, record_llm_call

load_dotenv()

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b")


def scrub_pii(text: str) -> str:
    if not text:
        return text
    return PHONE_RE.sub("[REDACTED_PHONE]", EMAIL_RE.sub("[REDACTED_EMAIL]", text))


def _allowed_providers() -> List[str]:
    privacy_mode = os.getenv("PRIVACY_MODE", "standard").strip().lower()
    primary = os.getenv("LLM_PRIMARY", "tcs").strip().lower()
    fallbacks = [
        p.strip().lower()
        for p in os.getenv("LLM_FALLBACKS", "gemini,ollama").split(",")
        if p.strip()
    ]
    chain = [primary] + [p for p in fallbacks if p != primary]

    if privacy_mode == "strict_local":
        return ["ollama"]
    if privacy_mode == "enterprise_only":
        return [p for p in chain if p in ("tcs", "ollama")]
    return chain


def _get_model_name(name: str) -> str:
    if name == "tcs":
        return os.getenv("TCS_LLM_MODEL", "tcs-default").strip() or "tcs-default"
    if name == "gemini":
        return os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    if name == "ollama":
        return os.getenv("LOCAL_LLM_MODEL", "gemma3:4b").strip() or "gemma3:4b"
    return name


def _build_provider(name: str):
    if name == "tcs":
        api_key = os.getenv("TCS_LLM_API_KEY", "").strip()
        base_url = os.getenv("TCS_LLM_BASE_URL", "").strip()
        model = os.getenv("TCS_LLM_MODEL", "").strip()
        if not (api_key and base_url and model) or api_key == "your_tcs_api_key_here":
            return None
        from langchain_openai import ChatOpenAI

        verify_ssl = os.getenv("TCS_LLM_VERIFY_SSL", "true").lower() != "false"
        return ChatOpenAI(
            api_key=api_key,
            base_url=base_url,
            model=model,
            temperature=0,
            timeout=30,
            max_retries=1,
            use_responses_api=False,
            http_client=httpx.Client(verify=verify_ssl),
        )

    if name == "gemini":
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            return None
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            google_api_key=api_key,
            temperature=0,
        )

    if name == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            base_url=os.getenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:11434"),
            model=os.getenv("LOCAL_LLM_MODEL", "gemma3:4b"),
            temperature=0,
            client_kwargs={"timeout": 120},
        )

    return None


def _extract_json_object(raw_text: str) -> dict:
    text = raw_text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("No valid JSON object found in LLM response.")


def _extract_usage(raw_response, prompt_text: str, output_text: str) -> Tuple[int, int]:
    usage = getattr(raw_response, "usage_metadata", None) or {}
    in_tok = usage.get("input_tokens") or usage.get("prompt_tokens")
    out_tok = usage.get("output_tokens") or usage.get("completion_tokens")
    if not in_tok:
        in_tok = estimate_tokens(prompt_text)
    if not out_tok:
        out_tok = estimate_tokens(output_text)
    return int(in_tok), int(out_tok)


def invoke_llm(
    prompt: str,
    structured_schema=None,
    call_name: str = "llm_call",
) -> Tuple[Optional[Any], str]:
    """
    Routes TCS (primary) -> Gemini (secondary) -> Ollama (fallback).
    Logs per-call tokens, latency, and cost to the AI Monitor / Langfuse collector,
    and falls back to JSON parsing if an enterprise gateway does not support
    native structured output.
    """
    safe_prompt = scrub_pii(prompt)
    providers = _allowed_providers()
    primary = providers[0] if providers else "offline"

    for name in providers:
        llm = _build_provider(name)
        if llm is None:
            continue

        model_name = _get_model_name(name)
        t_call = time.perf_counter()

        # Attempt 1: Native structured output
        if structured_schema is not None:
            try:
                if name == "ollama":
                    runnable = llm.with_structured_output(structured_schema, method="json_schema")
                else:
                    runnable = llm.with_structured_output(structured_schema)
                result = runnable.invoke(safe_prompt)
                if result is not None:
                    in_tok, out_tok = _extract_usage(result, safe_prompt, str(result))
                    record_llm_call(
                        call_name=call_name,
                        provider=name,
                        model_name=model_name,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        latency_ms=int((time.perf_counter() - t_call) * 1000),
                        status="success",
                    )
                    label = name if name == primary else f"{name} (fallback)"
                    return result, label
            except Exception as exc:
                print(f"[LLM Router] {name} native structured output failed: {exc}")

            # Attempt 2: Plain completion + JSON schema parsing (works on all gateways)
            try:
                schema_json = json.dumps(structured_schema.model_json_schema(), indent=2)
                json_prompt = (
                    f"{safe_prompt}\n\n"
                    f"Return ONLY a valid JSON object matching this schema (no markdown or extra text):\n{schema_json}"
                )
                raw = llm.invoke(json_prompt)
                content = raw.content if hasattr(raw, "content") else str(raw)
                if isinstance(content, list):
                    content = " ".join(str(part) for part in content)
                parsed = _extract_json_object(content)
                result = structured_schema.model_validate(parsed)

                in_tok, out_tok = _extract_usage(raw, json_prompt, content)
                record_llm_call(
                    call_name=call_name,
                    provider=name,
                    model_name=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=int((time.perf_counter() - t_call) * 1000),
                    status="success",
                )
                label = name if name == primary else f"{name} (fallback)"
                return result, label
            except Exception as exc:
                print(f"[LLM Router] {name} JSON fallback failed: {exc}")
                record_llm_call(
                    call_name=call_name,
                    provider=name,
                    model_name=model_name,
                    input_tokens=estimate_tokens(safe_prompt),
                    output_tokens=0,
                    latency_ms=int((time.perf_counter() - t_call) * 1000),
                    status="error",
                    error_message=str(exc)[:240],
                )
                continue
        else:
            try:
                result = llm.invoke(safe_prompt)
                content = result.content if hasattr(result, "content") else str(result)
                in_tok, out_tok = _extract_usage(result, safe_prompt, str(content))
                record_llm_call(
                    call_name=call_name,
                    provider=name,
                    model_name=model_name,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=int((time.perf_counter() - t_call) * 1000),
                    status="success",
                )
                label = name if name == primary else f"{name} (fallback)"
                return result, label
            except Exception as exc:
                print(f"[LLM Router] {name} invoke failed: {exc}")
                record_llm_call(
                    call_name=call_name,
                    provider=name,
                    model_name=model_name,
                    input_tokens=estimate_tokens(safe_prompt),
                    output_tokens=0,
                    latency_ms=int((time.perf_counter() - t_call) * 1000),
                    status="error",
                    error_message=str(exc)[:240],
                )
                continue

    print("[LLM Router] All configured providers failed — using offline deterministic fallback.")
    return None, "offline_deterministic"
