"""Gemini adapter (google-genai SDK). The only module that imports the vendor SDK.

The model name and API key come from the caller (the factory reads them from the environment).
HTTP 429 and 5xx are retried at most twice (Fixers R6.7) with exponential backoff, honouring ``Retry-After``
when the response carries one (capped); other errors fail at once.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from app.llm.client import LLMError

MAX_RETRIES = 2
MAX_RETRY_AFTER_S = 60.0
BASE_DELAY_S = 2.0
MAX_OUTPUT_TOKENS = 8192
TIMEOUT_MS = 120_000


def _retry_after(exc: Exception) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is None:
        return None
    try:
        value = float(headers.get("retry-after") or headers.get("Retry-After") or "")
    except (TypeError, ValueError, AttributeError):
        return None
    return min(max(value, 0.0), MAX_RETRY_AFTER_S)


def _is_retryable(code: int | None) -> bool:
    return code == 429 or (code is not None and 500 <= code <= 599)


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        sdk: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key or not model:
            raise LLMError("GEMINI_API_KEY and GEMINI_MODEL are required")
        if sdk is None:
            from google import genai  # vendor import is allowed only in this package
            from google.genai import types

            sdk = _Sdk(genai, types)
        self._sdk = sdk
        self._client = sdk.make_client(api_key, TIMEOUT_MS)
        self._model = model
        self._sleep = sleep

    def complete(self, system: str, prompt: str) -> str:
        last: str = "unknown error"
        for attempt in range(MAX_RETRIES + 1):
            try:
                text = self._sdk.generate(self._client, self._model, system, prompt)
            except Exception as exc:  # noqa: BLE001 - classified below, never re-raised raw
                code = getattr(exc, "code", None)
                last = f"{type(exc).__name__}" + (f" (HTTP {code})" if isinstance(code, int) else "")
                if _is_retryable(code if isinstance(code, int) else None) and attempt < MAX_RETRIES:
                    wait = _retry_after(exc)
                    self._sleep(wait if wait is not None else BASE_DELAY_S * (2**attempt))
                    continue
                raise LLMError(f"Gemini call failed: {last}") from None
            if not text:
                raise LLMError("Gemini returned an empty reply")
            return text
        raise LLMError(f"Gemini call failed: {last}")


class _Sdk:
    """Thin wrapper so tests can replace the SDK without importing it."""

    def __init__(self, genai: Any, types: Any) -> None:
        self._genai = genai
        self._types = types

    def make_client(self, api_key: str, timeout_ms: int) -> Any:
        return self._genai.Client(api_key=api_key, http_options=self._types.HttpOptions(timeout=timeout_ms))

    def generate(self, client: Any, model: str, system: str, prompt: str) -> str:
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0.2,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        response = client.models.generate_content(model=model, contents=prompt, config=config)
        return response.text or ""
