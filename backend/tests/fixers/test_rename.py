"""Tests for rename-package and relax-pins on native build failures (Fixers task 6.2)."""
from __future__ import annotations

import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.apply import apply_patch
from app.fixers.base import FailureContext, Fixer, Patch
from app.fixers.pins import normalize_name, parse_requirements
from app.fixers.registry import Registry
from app.fixers.relax import RelaxPins
from app.fixers.rename import RenamePackage

REPOS = Path(__file__).parent.parent / "fixtures" / "repos"

PIL_LOG = (
    "Collecting PIL\n"
    "ERROR: Could not find a version that satisfies the requirement PIL (from versions: none)\n"
    "ERROR: No matching distribution found for PIL\n"
)


def ctx(cause: str, log: str, manifest: str | None = "requirements.txt", hints: tuple[str, ...] = ()) -> FailureContext:
    return FailureContext(
        primary_cause=cause,
        log_text=log,
        install_manifest=manifest,
        failure_fingerprint="fp",
        fixer_hints=hints,
    )


def pil_failure() -> FailureContext:
    return ctx("package-not-found", PIL_LOG)


def ws_with(tmp_path: Path, **files: str) -> Path:
    for name, content in files.items():
        (tmp_path / name.replace("__", ".")).write_bytes(content.encode("utf-8"))
    return tmp_path


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def apply(ws: Path, patch: Patch) -> None:
    apply_patch(ws, patch)


# ---------------------------------------------------------------------------
# rename-package
# ---------------------------------------------------------------------------


def test_protocol_and_matches() -> None:
    fixer = RenamePackage()
    assert isinstance(fixer, Fixer) and fixer.id == "rename-package"
    assert fixer.matches(pil_failure())
    assert not fixer.matches(ctx("native-build-failure", PIL_LOG))
    assert not fixer.matches(ctx("package-not-found", "satisfies the requirement vanished-package==1"))


def test_bare_pil_line_becomes_pillow(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="Django==1.5\r\nPIL\r\nsix==1.0")
    patch = RenamePackage().plan(ws, pil_failure())
    assert patch is not None and patch.fixer_id == "rename-package"
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "Django==1.5\r\nPillow\r\nsix==1.0"


def test_pinned_pil_drops_pin_keeps_comment_and_marker(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="# imaging\nPIL==1.1.7  # old\nsix==1.0\n")
    patch = RenamePackage().plan(ws, pil_failure())
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "# imaging\nPillow  # old\nsix==1.0\n"

    (tmp_path / "m").mkdir()
    ws2 = ws_with(tmp_path / "m", requirements__txt="PIL==1.1.7; python_version>'2'\n")
    patch2 = RenamePackage().plan(ws2, pil_failure())
    assert patch2 is not None
    apply(ws2, patch2)
    assert read(ws2 / "requirements.txt") == "Pillow; python_version>'2'\n"


def test_open_data_catalog_fixture(tmp_path: Path) -> None:
    original = read(REPOS / "open-data-catalog" / "requirements.txt")
    assert "PIL==1.1.7" in original
    ws = ws_with(tmp_path, requirements__txt=original)
    patch = RenamePackage().plan(ws, pil_failure())
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == original.replace("PIL==1.1.7", "Pillow")


def test_idempotent(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="PIL==1.1.7\n")
    patch = RenamePackage().plan(ws, pil_failure())
    assert patch is not None
    apply(ws, patch)
    assert RenamePackage().plan(ws, pil_failure()) is None


def test_none_when_target_already_present_or_old_absent(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="PIL\nPillow==9.0\n")
    assert RenamePackage().plan(ws, pil_failure()) is None
    (tmp_path / "x").mkdir()
    ws2 = ws_with(tmp_path / "x", requirements__txt="six==1.0\n")
    assert RenamePackage().plan(ws2, pil_failure()) is None


def test_setup_py_install_requires_literal_is_renamed(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, setup__py="setup(install_requires=['PIL>=1.1', 'six==1.0'])\n")
    patch = RenamePackage().plan(ws, ctx("package-not-found", PIL_LOG, manifest="setup.py"))
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "setup.py") == "setup(install_requires=['Pillow', 'six==1.0'])\n"


def test_other_table_entries(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="sklearn==0.0\npycrypto>=2.6\n")
    for name in ("sklearn", "pycrypto"):
        log = f"ERROR: Could not find a version that satisfies the requirement {name} (from versions: none)"
        patch = RenamePackage().plan(ws, ctx("package-not-found", log))
        assert patch is not None
        apply(ws, patch)
    assert read(ws / "requirements.txt") == "scikit-learn\npycryptodome\n"


def test_distribute_line_is_deleted(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="Django==1.5\r\ndistribute==0.7.3  # old\r\nsix==1.0\r\n")
    log = "ERROR: Could not find a version that satisfies the requirement distribute==0.7.3"
    failure = ctx("package-not-found", log)
    assert RenamePackage().matches(failure)
    patch = RenamePackage().plan(ws, failure)
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "Django==1.5\r\nsix==1.0\r\n"
    assert RenamePackage().plan(ws, failure) is None


def test_mysql_python_is_unsupported(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="MySQL-python==1.2.5\n")
    log = "ERROR: Could not find a version that satisfies the requirement MySQL-python==1.2.5"
    failure = ctx("package-not-found", log)
    assert RenamePackage().plan(ws, failure) is None
    assert not RenamePackage().matches(failure)


# ---------------------------------------------------------------------------
# relax-pins on native-build-failure
# ---------------------------------------------------------------------------


def test_relax_matches_native_failure_only_with_failed_wheel_line() -> None:
    fixer = RelaxPins()
    assert fixer.matches(ctx("native-build-failure", "ERROR: Failed building wheel for Twisted"))
    assert not fixer.matches(ctx("native-build-failure", "error in django-guardian setup command: x"))
    assert not fixer.matches(ctx("native-build-failure", "gcc failed"))


def test_relax_removes_twisted_pin_in_channels_example(tmp_path: Path) -> None:
    original = read(REPOS / "channels-example" / "requirements.txt")
    ws = ws_with(tmp_path, requirements__txt=original)
    failure = ctx("native-build-failure", "Building wheel for Twisted\nERROR: Failed building wheel for Twisted\n")
    patch = RelaxPins().plan(ws, failure)
    assert patch is not None and [e.path for e in patch.file_edits] == ["requirements.txt"]
    apply(ws, patch)
    assert read(ws / "requirements.txt") == original.replace("Twisted==15.5.0", "Twisted")
    assert RelaxPins().plan(ws, failure) is None


def test_relax_native_unpinned_package_plans_nothing(tmp_path: Path) -> None:
    ws = ws_with(tmp_path, requirements__txt="Twisted\nsix==1.0\n")
    assert RelaxPins().plan(ws, ctx("native-build-failure", "Failed building wheel for Twisted")) is None


# ---------------------------------------------------------------------------
# Registry order
# ---------------------------------------------------------------------------


def test_registry_falls_through_from_relax_pins_to_rename_package(tmp_path: Path) -> None:
    from app.ritual.glue import default_registry

    ws = ws_with(tmp_path, requirements__txt="PIL\nsix==1.0\n")
    failure = ctx("package-not-found", PIL_LOG, hints=("relax-pins", "rename-package"))
    registry: Registry = default_registry()
    tried: set[tuple[str, str]] = set()

    first = registry.next_fixer(failure, tried).fixer
    assert first is not None and first.id == "relax-pins"
    assert first.plan(ws, failure) is None  # unpinned PIL: nothing to relax
    tried.add((first.id, failure.failure_fingerprint))  # a no-op is not an attempt

    second = registry.next_fixer(failure, tried).fixer
    assert second is not None and second.id == "rename-package"
    patch = second.plan(ws, failure)
    assert patch is not None
    apply(ws, patch)
    assert read(ws / "requirements.txt") == "Pillow\nsix==1.0\n"


def test_rules_hints_updated() -> None:
    from app.autopsy.rules import RULES

    hints = {r.cause: r.fixer_hints for r in RULES}
    assert hints["package-not-found"] == ["relax-pins", "rename-package"]
    assert hints["native-build-failure"] == ["swap-binary-wheel", "relax-pins", "apt-deps"]


# ---------------------------------------------------------------------------
# Property: only lines of the target package change
# ---------------------------------------------------------------------------

_OTHER = st.sampled_from(["Django", "six", "requests", "Pillow-extras", "pilot", "numpy"])
_SPEC = st.sampled_from(["", "==1.0", ">=2,<3", "<=0.5"])
_COMMENT = st.sampled_from(["", "  # note"])
_EOL = st.sampled_from(["\n", "\r\n"])
_LINE = st.one_of(
    st.tuples(_OTHER, _SPEC, _COMMENT, _EOL).map(lambda t: (False, "".join(t[:3]), t[3])),
    st.tuples(st.sampled_from(["PIL", "pil"]), _SPEC, _COMMENT, _EOL).map(lambda t: (True, "".join(t[:3]), t[3])),
    st.tuples(st.sampled_from(["# comment", "", "-r other.txt"]), _EOL).map(lambda t: (False, t[0], t[1])),
)


@settings(max_examples=100, deadline=None)
@given(st.lists(_LINE, min_size=0, max_size=12))
def test_property_only_target_lines_change(tmp_path_factory, lines) -> None:  # type: ignore[no-untyped-def]
    text = "".join(raw + eol for _, raw, eol in lines)
    ws = tmp_path_factory.mktemp("ws")
    (ws / "requirements.txt").write_bytes(text.encode("utf-8"))
    patch = RenamePackage().plan(ws, pil_failure())
    if patch is None:
        return
    new_text = patch.file_edits[0].content or ""
    old_lines = text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    assert len(old_lines) == len(new_lines)
    for old, new in zip(old_lines, new_lines):
        parsed = parse_requirements(old)[0]
        if parsed.kind == "requirement" and normalize_name(parsed.name or "") == "pil":
            assert new.startswith("Pillow")
            assert new.endswith(old[len(old.rstrip("\r\n")) :])  # line ending kept
        else:
            assert new == old
