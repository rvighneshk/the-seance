"""Provider-neutral LLM interface. The default client is the null client."""
from __future__ import annotations

from typing import Protocol, runtime_checkable


class LLMError(Exception):
    """A model call failed. The message is short and safe to log (no prompt or response text)."""


class LLMDisabled(LLMError):
    """The LLM is switched off (null client)."""


@runtime_checkable
class LLMClient(Protocol):
    """One method: send a system instruction and a prompt, get text back."""

    def complete(self, system: str, prompt: str) -> str:
        """Return the model's text reply. Raises ``LLMError`` on any failure."""
        ...


class NullClient:
    """Default client. Never contacts anything."""

    def complete(self, system: str, prompt: str) -> str:
        raise LLMDisabled("LLM is disabled")
