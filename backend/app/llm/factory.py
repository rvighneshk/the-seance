"""Choose the LLM client. Everything defaults to the null client.

A real client is built only when ALL of these hold:
  * LLM_ENABLED is "true" in the environment,
  * HOSTED_MODE is not "true" (hosted mode never enables the LLM),
  * the caller passes ``consent=True`` (the user agreed to send repository code to the provider),
  * GEMINI_API_KEY and GEMINI_MODEL are set.
"""
from __future__ import annotations

from collections.abc import Mapping

from app.llm.client import LLMClient, NullClient


class LLMNotAllowed(Exception):
    """The LLM was requested but a precondition is missing. The message says which one."""


def _flag(env: Mapping[str, str], name: str) -> bool:
    return env.get(name, "").strip().lower() == "true"


def build_client(env: Mapping[str, str], *, consent: bool, requested: bool) -> LLMClient:
    """Return the null client unless the LLM was requested; raise ``LLMNotAllowed`` if it cannot be used."""
    if not requested:
        return NullClient()
    if _flag(env, "HOSTED_MODE"):
        raise LLMNotAllowed("the LLM is never enabled in hosted mode (HOSTED_MODE=true)")
    if not _flag(env, "LLM_ENABLED"):
        raise LLMNotAllowed("set LLM_ENABLED=true in .env to use the LLM")
    if not consent:
        raise LLMNotAllowed(
            "pass --i-consent-to-send-code: failure logs and repository files will be sent to the model provider, "
            "and free-tier prompts may be used by the provider to improve its products"
        )
    key = env.get("GEMINI_API_KEY", "").strip()
    model = env.get("GEMINI_MODEL", "").strip()
    if not key or not model:
        raise LLMNotAllowed("set GEMINI_API_KEY and GEMINI_MODEL in .env")
    from app.llm.gemini import GeminiClient

    return GeminiClient(key, model)
