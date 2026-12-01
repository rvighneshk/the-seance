"""Tests for ritual/boot.py (Ritual task 7 and 7.1)."""
from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import BuildRecipe
from app.ritual.boot import BootResult, boot_check, make_boot
from app.ritual.models import BootResult as BootResultEvent
from app.ritual.models import BootStarted, RitualConfig
from app.sandbox.runner import DockerRunner, FakeRunner, FakeService, ServiceError

SMOKE = {
    "command": "python app.py",
    "container_port": 8000,
    "url_path": "/health",
    "expect_http_status": 200,
}
CONFIG = RitualConfig(boot_timeout_s=10)
RECIPE = BuildRecipe()


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Harness:
    def __init__(self, service: FakeService | None = None) -> None:
        self.service = service or FakeService(url="http://127.0.0.1:5555", log_text="booting\n")
        self.runner = FakeRunner([], services=[self.service])
        self.clock = FakeClock()
        self.events: list[BaseModel] = []
        self.fetched: list[str] = []

    def run(
        self,
        statuses: list[int | None] | Callable[[str], int | None],
        smoke: Any = SMOKE,
        config: RitualConfig = CONFIG,
    ) -> BootResult:
        seq = statuses

        def fetch(url: str) -> int | None:
            self.fetched.append(url)
            if callable(seq):
                return seq(url)
            return seq[min(len(self.fetched) - 1, len(seq) - 1)]

        return boot_check(
            Path("."), RECIPE, smoke, self.runner, config, self.events.append,
            self.clock, sleep=self.clock.sleep, fetch=fetch,
        )


def event_types(h: Harness) -> list[str]:
    return [getattr(e, "type", "") for e in h.events]


def test_success_on_first_poll() -> None:
    h = Harness()
    result = h.run([200])
    assert result.ok and result.status == "ok"
    assert result.url == "http://127.0.0.1:5555/health"
    assert h.fetched == ["http://127.0.0.1:5555/health"]
    assert h.service.stopped
    assert event_types(h) == ["boot.started", "boot.result"]
    started = h.events[0]
    assert isinstance(started, BootStarted) and started.command == "python app.py"
    final = h.events[1]
    assert isinstance(final, BootResultEvent) and final.ok and final.http_status == 200
    call = h.runner.service_calls[0]
    assert (call.command, call.container_port) == ("python app.py", 8000)
    assert call.ttl_s > CONFIG.boot_timeout_s


def test_success_after_n_polls() -> None:
    h = Harness()
    result = h.run([None, None, 503, 200])
    assert result.ok
    assert len(h.fetched) == 4
    assert h.clock.now == 3.0  # one second between polls
    assert h.service.stopped


def test_wrong_status() -> None:
    h = Harness()
    result = h.run([500])
    assert not result.ok and result.status == "wrong-status"
    assert "500" in result.detail and "200" in result.detail
    assert h.service.stopped
    final = h.events[-1]
    assert isinstance(final, BootResultEvent) and final.http_status == 500 and not final.timed_out


def test_timeout_with_fake_clock() -> None:
    h = Harness()
    result = h.run([None])
    assert not result.ok and result.status == "timeout"
    assert "10s" in result.detail
    assert h.clock.now >= 10.0
    assert len(h.fetched) == 11
    assert h.service.stopped
    final = h.events[-1]
    assert isinstance(final, BootResultEvent) and final.timed_out


def test_expected_non_200_status() -> None:
    h = Harness()
    result = h.run([302], smoke={**SMOKE, "expect_http_status": 302})
    assert result.ok


def test_early_exit() -> None:
    svc = FakeService(url="http://127.0.0.1:5555", log_text="Traceback\nImportError: no module django\n",
                      statuses=[True, False])
    h = Harness(svc)
    result = h.run([None])
    assert not result.ok and result.status == "exited"
    assert "exited" in result.detail
    assert "ImportError" in result.detail
    assert len(h.fetched) == 1
    assert svc.stopped


def test_log_tail_limited_to_80_and_scrubbed() -> None:
    lines = [f"line {i}" for i in range(200)]
    lines.append("token ghp_" + "a" * 36)
    svc = FakeService(url="http://127.0.0.1:5555", log_text="\n".join(lines))
    h = Harness(svc)
    result = h.run([200])
    assert len(result.log_tail) == 80
    assert result.log_tail[0] == "line 121"
    assert not any("ghp_" in line for line in result.log_tail)
    final = h.events[-1]
    assert isinstance(final, BootResultEvent) and len(final.log_tail) == 80


@pytest.mark.parametrize(
    ("smoke", "fragment"),
    [
        (None, "no smoke_test"),
        ({}, "command is missing"),
        ({"command": None}, "command is missing"),
        ({"command": "   "}, "command is missing"),
        ({"command": "x", "container_port": 0}, "invalid smoke_test"),
        ({"command": "x", "container_port": "80"}, "invalid smoke_test"),
        ({"command": "x", "url_path": "health"}, "url_path"),
        ({"command": "x", "url_path": "//evil.example/"}, "url_path"),
        ({"command": "x", "url_path": "/a b"}, "url_path"),
        ({"command": "x", "expect_http_status": 99}, "expect_http_status"),
        ({"command": "x", "expect_http_status": 200.5}, "invalid smoke_test"),
    ],
)
def test_invalid_or_missing_smoke_config(smoke: Any, fragment: str) -> None:
    h = Harness()
    result = h.run([200], smoke=smoke)
    assert not result.ok and result.status == "invalid-config"
    assert fragment in result.detail
    assert h.runner.service_calls == []
    assert h.fetched == []
    assert event_types(h) == ["boot.result"]


def test_start_failure_reported() -> None:
    class Failing(FakeRunner):
        def start_service(self, *args: Any, **kwargs: Any) -> Any:
            raise ServiceError("docker run failed: no such image")

    h = Harness()
    h.runner = Failing([])
    result = h.run([200])
    assert not result.ok and result.status == "start-failed"
    assert "no such image" in result.detail


def test_service_stopped_when_polling_raises() -> None:
    h = Harness()

    def boom(url: str) -> int | None:
        raise RuntimeError("poll exploded")

    with pytest.raises(RuntimeError):
        h.run(boom)
    assert h.service.stopped


def test_service_stopped_when_is_running_raises() -> None:
    class Bad(FakeService):
        def is_running(self) -> bool:
            raise RuntimeError("docker gone")

    svc = Bad(url="http://127.0.0.1:5555")
    h = Harness(svc)
    with pytest.raises(RuntimeError):
        h.run([200])
    assert svc.stopped


def test_non_loopback_url_is_refused() -> None:
    svc = FakeService(url="http://0.0.0.0:5555")
    h = Harness(svc)
    result = h.run([200])
    assert not result.ok and h.fetched == [] and svc.stopped


# ---------------------------------------------------------------------------
# Loop adapter
# ---------------------------------------------------------------------------


def test_make_boot_adapter_ok_and_failure() -> None:
    h = Harness()
    boot = make_boot(h.runner, SMOKE, h.clock, sleep=h.clock.sleep, fetch=lambda url: 200)
    outcome = boot(Path("."), RECIPE, CONFIG, h.events.append)
    assert outcome.ok and outcome.detail == ""

    h2 = Harness()
    boot2 = make_boot(h2.runner, SMOKE, h2.clock, sleep=h2.clock.sleep, fetch=lambda url: 404)
    outcome2 = boot2(Path("."), RECIPE, CONFIG, h2.events.append)
    assert not outcome2.ok and "404" in outcome2.detail


def test_make_boot_never_raises() -> None:
    h = Harness()

    def boom(url: str) -> int | None:
        raise RuntimeError("x")

    boot = make_boot(h.runner, SMOKE, h.clock, sleep=h.clock.sleep, fetch=boom)
    outcome = boot(Path("."), RECIPE, CONFIG, h.events.append)
    assert not outcome.ok and "crashed" in outcome.detail
    assert h.service.stopped


def test_adapter_plugs_into_run_ritual_signature() -> None:
    import inspect

    from app.ritual.loop import run_ritual

    assert "boot" in inspect.signature(run_ritual).parameters
    assert callable(make_boot(FakeRunner([]), SMOKE))


# ---------------------------------------------------------------------------
# Integration (real Docker)
# ---------------------------------------------------------------------------


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("RUN_DOCKER_TESTS") != "1", reason="set RUN_DOCKER_TESTS=1 to run")
def test_real_http_server_boot(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<h1>alive</h1>", encoding="utf-8")
    events: list[BaseModel] = []
    smoke = {"command": "python -m http.server 8000", "container_port": 8000,
             "url_path": "/", "expect_http_status": 200}
    result = boot_check(
        tmp_path, RECIPE, smoke, DockerRunner(), RitualConfig(boot_timeout_s=60), events.append
    )
    assert result.ok, result.detail
    assert result.status == "ok"
    assert [getattr(e, "type", "") for e in events] == ["boot.started", "boot.result"]


def test_make_boot_passes_the_log_tail_to_the_loop_on_failure() -> None:
    svc = FakeService(url="http://127.0.0.1:5555", log_text="booting\nImportError: no get_cache\n", statuses=[False])
    h = Harness(svc)
    boot = make_boot(h.runner, SMOKE, h.clock, sleep=h.clock.sleep, fetch=lambda url: None)
    outcome = boot(Path("."), RECIPE, CONFIG, h.events.append)
    assert not outcome.ok and "ImportError: no get_cache" in outcome.log

    ok = make_boot(Harness().runner, SMOKE, h.clock, sleep=h.clock.sleep, fetch=lambda url: 200)
    assert ok(Path("."), RECIPE, CONFIG, h.events.append).log == ""
