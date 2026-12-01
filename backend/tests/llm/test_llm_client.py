"""Tests for the LLM client factory and the Gemini adapter's retry logic (fake SDK, no network)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.llm.client import LLMDisabled, LLMError, NullClient
from app.llm.factory import LLMNotAllowed, build_client
from app.llm.gemini import MAX_RETRIES, GeminiClient

GOOD_ENV = {"LLM_ENABLED": "true", "GEMINI_API_KEY": "test-key-123", "GEMINI_MODEL": "some-model"}


def test_null_client_is_the_default() -> None:
    client = build_client({}, consent=False, requested=False)
    assert isinstance(client, NullClient)
    with pytest.raises(LLMDisabled):
        client.complete("s", "p")


@pytest.mark.parametrize(
    ("env", "consent", "fragment"),
    [
        ({**GOOD_ENV, "HOSTED_MODE": "true"}, True, "hosted"),
        ({**GOOD_ENV, "LLM_ENABLED": "false"}, True, "LLM_ENABLED"),
        (GOOD_ENV, False, "consent"),
        ({**GOOD_ENV, "GEMINI_API_KEY": ""}, True, "GEMINI_API_KEY"),
        ({**GOOD_ENV, "GEMINI_MODEL": ""}, True, "GEMINI_MODEL"),
    ],
)
def test_a_requested_llm_needs_every_precondition(env: dict[str, str], consent: bool, fragment: str) -> None:
    with pytest.raises(LLMNotAllowed) as err:
        build_client(env, consent=consent, requested=True)
    assert fragment in str(err.value)
    assert "test-key-123" not in str(err.value)


def test_all_preconditions_give_a_gemini_client() -> None:
    assert isinstance(build_client(GOOD_ENV, consent=True, requested=True), GeminiClient)


class HttpError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"boom {code} secret-body")
        self.code = code


class FakeSdk:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = outcomes
        self.calls = 0

    def make_client(self, api_key: str, timeout_ms: int) -> object:
        return object()

    def generate(self, client: object, model: str, system: str, prompt: str) -> str:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return str(outcome)


def gemini(outcomes: list[object]) -> tuple[GeminiClient, FakeSdk, list[float]]:
    sdk = FakeSdk(outcomes)
    sleeps: list[float] = []
    return GeminiClient("key", "model", sdk=sdk, sleep=sleeps.append), sdk, sleeps


def test_retries_429_and_5xx_then_succeeds() -> None:
    client, sdk, sleeps = gemini([HttpError(429), HttpError(503), "{}"])
    assert client.complete("s", "p") == "{}"
    assert sdk.calls == 3 and sleeps == [2.0, 4.0]


def test_does_not_retry_client_errors() -> None:
    client, sdk, sleeps = gemini([HttpError(400), "{}"])
    with pytest.raises(LLMError) as err:
        client.complete("s", "p")
    assert sdk.calls == 1 and sleeps == []
    assert "secret-body" not in str(err.value) and "HTTP 400" in str(err.value)


def test_retries_are_bounded() -> None:
    client, sdk, _ = gemini([HttpError(500)] * (MAX_RETRIES + 5))
    with pytest.raises(LLMError):
        client.complete("s", "p")
    assert sdk.calls == MAX_RETRIES + 1


def test_empty_reply_is_an_error() -> None:
    client, _, _ = gemini([""])
    with pytest.raises(LLMError):
        client.complete("s", "p")


class RetryAfterError(HttpError):
    def __init__(self, code: int, seconds: str) -> None:
        super().__init__(code)
        self.response = type("R", (), {"headers": {"retry-after": seconds}})()


def test_retry_after_is_honoured_and_capped() -> None:
    client, _, sleeps = gemini([RetryAfterError(429, "7"), RetryAfterError(429, "9999"), "{}"])
    assert client.complete("s", "p") == "{}"
    assert sleeps == [7.0, 60.0]


def test_at_most_two_retries() -> None:
    assert MAX_RETRIES == 2
