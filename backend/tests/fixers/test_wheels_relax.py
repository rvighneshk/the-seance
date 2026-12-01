"""Tests for pypi.py, swap-binary-wheel and relax-pins (Fixers task 6 and 6.1)."""
from __future__ import annotations

import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers import pypi as pypi_module
from app.fixers.apply import apply_patch
from app.fixers.base import FailureContext, Fixer, Patch
from app.fixers.pins import parse_requirements
from app.fixers.pypi import FakePyPIClient, HttpPyPIClient, PyPIClient
from app.fixers.relax import RelaxPins, extract_package_name, relaxed_specifier
from app.fixers.wheels import SwapBinaryWheel

FIXTURES = Path(__file__).parent.parent / "fixtures"
REPOS = FIXTURES / "repos"
LOGS = FIXTURES / "logs"


def ctx(cause: str, log: str = "", manifest: str | None = "requirements.txt") -> FailureContext:
    return FailureContext(
        primary_cause=cause, log_text=log, install_manifest=manifest, failure_fingerprint="fp"
    )


def read_log(name: str) -> str:
    return (LOGS / name).read_text(encoding="utf-8", errors="replace")


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def ws_with(tmp_path: Path, **files: str) -> Path:
    for name, content in files.items():
        (tmp_path / name.replace("__", ".")).write_bytes(content.encode("utf-8"))
    return tmp_path


def apply(ws: Path, patch: Patch) -> None:
    apply_patch(ws, patch)


# ---------------------------------------------------------------------------
# PyPI clients
# ---------------------------------------------------------------------------


def test_fake_client_behaviours() -> None:
    fake = FakePyPIClient(["Django", "django-guardian"])
    assert isinstance(fake, PyPIClient)
    assert fake.exists("django") is True
    assert fake.exists("Django_Guardian") is True  # PEP 503 normalization
    assert fake.exists("vanished-package") is False
    assert fake.calls == ["django", "Django_Guardian", "vanished-package"]
    assert FakePyPIClient(["x"], unavailable=True).exists("x") is None


class _Resp:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_http_client_maps_responses_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def fake_urlopen(request: Any, timeout: float) -> _Resp:
        seen.append((request.full_url, timeout))
        return _Resp(200)

    monkeypatch.setattr(pypi_module.urllib.request, "urlopen", fake_urlopen)
    client = HttpPyPIClient(timeout=2.0)
    assert client.exists("Django_Guardian") is True
    assert seen == [("https://pypi.org/pypi/django-guardian/json", 2.0)]

    def not_found(request: Any, timeout: float) -> _Resp:
        raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(pypi_module.urllib.request, "urlopen", not_found)
    assert client.exists("nope") is False

    def server_error(request: Any, timeout: float) -> _Resp:
        raise urllib.error.HTTPError(request.full_url, 503, "err", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(pypi_module.urllib.request, "urlopen", server_error)
    assert client.exists("x") is None

    def timeout(request: Any, timeout: float) -> _Resp:
        raise TimeoutError

    monkeypatch.setattr(pypi_module.urllib.request, "urlopen", timeout)
    assert client.exists("x") is None


def test_http_client_rejects_unusable_names_without_requesting(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise AssertionError("network must not be used")

    monkeypatch.setattr(pypi_module.urllib.request, "urlopen", boom)
    for bad in ("", "a/b", "x y", "../etc", "a?b=1"):
        assert HttpPyPIClient().exists(bad) is None


# ---------------------------------------------------------------------------
# swap-binary-wheel
# ---------------------------------------------------------------------------


def test_swap_protocol_and_matches() -> None:
    fixer = SwapBinaryWheel()
    assert isinstance(fixer, Fixer) and fixer.id == "swap-binary-wheel"
    assert fixer.matches(ctx("native-build-failure", read_log("channels-example.log")))
    assert fixer.matches(ctx("native-build-failure", "Error: pg_config executable not found"))
    assert not fixer.matches(ctx("native-build-failure", "mysql_config not found building mysqlclient"))
    assert not fixer.matches(ctx("package-not-found", "psycopg2"))


def test_channels_example_psycopg2_swapped_crlf_preserved_idempotent(tmp_path: Path) -> None:
    original = read(REPOS / "channels-example" / "requirements.txt")
    ws = ws_with(tmp_path, requirements__txt=original)
    failure = ctx("native-build-failure", read_log("channels-example.log"))
    patch = SwapBinaryWheel().plan(ws, failure)
    assert patch is not None and patch.env.pip_preinstall == ()
    apply(ws, patch)
    new = read(ws / "requirements.txt")
    assert new == original.replace("psycopg2==2.6.1\r\n", "psycopg2-binary\r\n")
    assert new != original and "\n" not in new.replace("\r\n", "")
    assert SwapBinaryWheel().plan(ws, failure) is None


def test_swap_keeps_marker_and_comment_and_skips_other_packages(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="psycopg2-foo==1\npsycopg2>=2.5 ; sys_platform != 'x'  # db\n")
    patch = SwapBinaryWheel().plan(ws, ctx("native-build-failure", "pg_config"))
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "psycopg2-foo==1\npsycopg2-binary ; sys_platform != 'x'  # db\n"


def test_swap_none_cases(tmp_path: Path) -> None:
    failure = ctx("native-build-failure", "pg_config")
    already = ws_with(tmp_path, requirements__txt="psycopg2==2.6\npsycopg2-binary\n")
    assert SwapBinaryWheel().plan(already, failure) is None
    absent_dir = tmp_path / "absent"
    absent_dir.mkdir()
    absent = ws_with(absent_dir, requirements__txt="Django==1.9\n")
    assert SwapBinaryWheel().plan(absent, failure) is None
    assert SwapBinaryWheel().plan(tmp_path / "nothing", failure) is None
    assert SwapBinaryWheel().plan(absent, ctx("native-build-failure", "mysql_config not found")) is None


# ---------------------------------------------------------------------------
# relax-pins: package name extraction
# ---------------------------------------------------------------------------


def test_extract_each_pattern_in_order() -> None:
    assert extract_package_name("error in django-guardian setup command: use_2to3") == "django-guardian"
    assert extract_package_name("  ERROR: Failed building wheel for pyfoo\nmore") == "pyfoo"
    assert (
        extract_package_name("ERROR: Could not find a version that satisfies the requirement vanished-package==0.3 (x)")
        == "vanished-package"
    )
    assert (
        extract_package_name("Could not find a version that satisfies the requirement other>=1\n") == "other"
    )
    assert extract_package_name("Collecting a==1\nCollecting b<2 (from a)\nERROR: boom\nCollecting c\n") == "b"
    assert extract_package_name("Collecting a==1\nCollecting z\n") == "z"  # no ERROR: whole log
    assert extract_package_name("nothing useful here") is None


def test_extract_priority() -> None:
    log = (
        "Collecting early\nFailed building wheel for second\n"
        "error in first setup command: x\nsatisfies the requirement third\n"
    )
    assert extract_package_name(log) == "first"
    assert extract_package_name("Failed building wheel for second\nsatisfies the requirement third") == "second"
    assert extract_package_name("satisfies the requirement third\nCollecting early") == "third"


def test_extract_from_real_logs() -> None:
    assert extract_package_name(read_log("django-userena.log")) == "django-guardian"
    assert extract_package_name(read_log("package_not_found_synthetic.log")) == "vanished-package"


def test_relax_matches_and_protocol() -> None:
    fixer = RelaxPins()
    assert isinstance(fixer, Fixer) and fixer.id == "relax-pins"
    assert fixer.matches(ctx("packaging-breakage", read_log("django-userena.log")))
    assert fixer.matches(ctx("package-not-found", read_log("package_not_found_synthetic.log")))
    assert not fixer.matches(ctx("packaging-breakage", "no name here"))
    assert not fixer.matches(ctx("native-build-failure", read_log("django-userena.log")))


def test_relaxed_specifier() -> None:
    assert relaxed_specifier("<=1.4.1") is None
    assert relaxed_specifier("==1.0") is None
    assert relaxed_specifier(">=1.0,<2") == ">=1.0"
    assert relaxed_specifier(">1,!=1.5,<3") == ">1,!=1.5"
    assert relaxed_specifier("~=1.4") is None
    assert relaxed_specifier("") is None


# ---------------------------------------------------------------------------
# relax-pins: real fixtures
# ---------------------------------------------------------------------------


def test_userena_guardian_upper_bound_removed_ordereddict_untouched(tmp_path: Path) -> None:
    original = read(REPOS / "django-userena" / "setup.py")
    ws = ws_with(tmp_path, setup__py=original)
    failure = ctx("packaging-breakage", read_log("django-userena.log"), manifest="setup.py")
    patch = RelaxPins(FakePyPIClient(["django-guardian"])).plan(ws, failure)
    assert patch is not None
    assert [e.path for e in patch.file_edits] == ["setup.py"]
    apply(ws, patch)
    new = read(ws / "setup.py")
    assert new == original.replace("'django-guardian<=1.4.1'", "'django-guardian'")
    assert "install_requires.append('ordereddict')" in new
    assert "'html2text==2014.12.29'" in new
    assert RelaxPins().plan(ws, failure) is None


def test_userena_ordereddict_literal_in_setup_py_is_left_alone(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, setup__py=read(REPOS / "django-userena" / "setup.py"))
    failure = ctx("package-not-found", "Collecting ordereddict\nERROR: no\n", manifest="setup.py")
    assert RelaxPins().plan(ws, failure) is None


def test_relax_also_edits_requirements_and_setup_but_only_target(tmp_path: Path) -> None:
    ws = ws_with(
        tmp_path,
        requirements__txt="Django==1.5\r\ndjango-guardian<=1.4.1  # pin\r\nsix==1.0\r\n",
        setup__py="install_requires = ['django-guardian<=1.4.1', 'six==1.0']\n",
    )
    failure = ctx("packaging-breakage", "error in django-guardian setup command: x")
    patch = RelaxPins().plan(ws, failure)
    assert patch is not None and {e.path for e in patch.file_edits} == {"requirements.txt", "setup.py"}
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "Django==1.5\r\ndjango-guardian  # pin\r\nsix==1.0\r\n"
    assert read(ws / "setup.py") == "install_requires = ['django-guardian', 'six==1.0']\n"


def test_wsgiref_line_deleted_from_open_data_catalog(tmp_path: Path) -> None:
    original = read(REPOS / "open-data-catalog" / "requirements.txt")
    ws = ws_with(tmp_path, requirements__txt=original)
    failure = ctx("package-not-found", "ERROR: No matching distribution found for wsgiref==0.1.2\n"
                  "Could not find a version that satisfies the requirement wsgiref==0.1.2\n")
    fake = FakePyPIClient()  # would say False, but backports are not looked up
    patch = RelaxPins(fake).plan(ws, failure)
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == original.replace("wsgiref==0.1.2\r\n", "")
    assert fake.calls == []
    assert RelaxPins(fake).plan(ws, failure) is None


@pytest.mark.parametrize("name", ["argparse", "ordereddict", "importlib", "WSGIref"])
def test_each_backport_deleted(tmp_path: Path, name: str) -> None:
    ws = ws_with(tmp_path, requirements__txt=f"a==1\n{name}==1.0\nb==2\n")
    patch = RelaxPins().plan(ws, ctx("package-not-found", f"satisfies the requirement {name}==1.0"))
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "a==1\nb==2\n"


def test_pypi_false_returns_none_true_and_unknown_proceed(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="vanished-package==0.3\n")
    failure = ctx("package-not-found", read_log("package_not_found_synthetic.log"))
    assert RelaxPins(FakePyPIClient()).plan(ws, failure) is None
    assert RelaxPins(FakePyPIClient(["vanished-package"])).plan(ws, failure) is not None
    assert RelaxPins(FakePyPIClient(unavailable=True)).plan(ws, failure) is not None
    assert RelaxPins().plan(ws, failure) is not None


def test_nothing_to_change_returns_none(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="foo\nbar>=1.0\n")
    assert RelaxPins().plan(ws, ctx("package-not-found", "satisfies the requirement foo")) is None
    assert RelaxPins().plan(ws, ctx("package-not-found", "satisfies the requirement missing==1")) is None
    assert RelaxPins().plan(ws, ctx("unknown", "satisfies the requirement bar<2")) is None
    assert RelaxPins().plan(tmp_path / "nope", ctx("package-not-found", "satisfies the requirement foo")) is None


# ---------------------------------------------------------------------------
# Property: only the target package's lines change
# ---------------------------------------------------------------------------

_names = st.sampled_from(["foo", "bar", "Foo_Bar", "baz-qux", "target", "Target", "tar.get", "wsgiref", "x1"])
_specs = st.sampled_from(["", "==1.0", "<=2.0", ">=1.0,<2", ">1", "~=1.4", "!=3"])
_comments = st.sampled_from(["", "  # c", " # pin"])
_eols = st.sampled_from(["\n", "\r\n"])


@st.composite
def _req_files(draw: st.DrawFn) -> str:
    n = draw(st.integers(0, 12))
    out = []
    for _ in range(n):
        kind = draw(st.integers(0, 5))
        if kind == 0:
            out.append("# comment" + draw(_eols))
        elif kind == 1:
            out.append(draw(_eols))
        else:
            out.append(draw(_names) + draw(_specs) + draw(_comments) + draw(_eols))
    return "".join(out)


@settings(max_examples=200, deadline=None)
@given(text=_req_files(), target=st.sampled_from(["target", "foo", "wsgiref", "baz_qux", "absent"]))
def test_property_only_target_lines_change(text: str, target: str, tmp_path_factory: pytest.TempPathFactory) -> None:
    ws = tmp_path_factory.mktemp("prop")
    (ws / "requirements.txt").write_bytes(text.encode("utf-8"))
    failure = ctx("package-not-found", f"error in {target} setup command: x")
    fixer = RelaxPins()
    patch = fixer.plan(ws, failure)
    from app.fixers.pins import normalize_name

    if patch is None:
        return
    new_text = patch.file_edits[0].content
    assert new_text is not None
    want = normalize_name(target)
    others_before = [ln.text for ln in parse_requirements(text) if ln.normalized_name != want]
    others_after = [ln.text for ln in parse_requirements(new_text) if ln.normalized_name != want]
    assert others_before == others_after
    # idempotent at plan level
    apply(ws, patch)
    assert fixer.plan(ws, failure) is None
