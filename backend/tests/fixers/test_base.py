"""Tests for backend/app/fixers/base.py — task 1 (models and fixer contract).

Coverage
--------
FileEdit validation
  - replace_text: requires old, requires new, requires count >= 1
  - delete_lines: requires start, requires end, requires start >= 1,
                  requires end >= 1, requires start <= end
  - write_file:   requires content
  - delete_file:  accepts no optional fields
  - all kinds:    valid construction succeeds; frozen after construction

EnvChanges
  - defaults to empty tuples; frozen

Patch
  - fingerprint is auto-computed when omitted
  - supplied fingerprint that matches is accepted
  - supplied fingerprint that does not match is rejected
  - frozen after construction

FailureContext
  - valid construction; frozen

Hypothesis property
  - fingerprint is stable across re-construction (same edits -> same hash)
  - fingerprint changes when any edit field changes
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.models import Signal
from app.fixers.base import (
    EnvChanges,
    FailureContext,
    FileEdit,
    Fixer,
    Patch,
    patch_fingerprint,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _replace(overrides: dict) -> FileEdit:
    base = dict(kind="replace_text", path="a.py", old="x", new="y", count=1)
    base.update(overrides)
    return FileEdit(**base)  # type: ignore[arg-type]


def _delete_lines(overrides: dict) -> FileEdit:
    base = dict(kind="delete_lines", path="a.py", start=1, end=3)
    base.update(overrides)
    return FileEdit(**base)  # type: ignore[arg-type]


def _write_file(overrides: dict) -> FileEdit:
    base = dict(kind="write_file", path="a.py", content="# new\n")
    base.update(overrides)
    return FileEdit(**base)  # type: ignore[arg-type]


def _minimal_patch(**overrides) -> Patch:
    base: dict = dict(
        fixer_id="test-fixer",
        description="a patch",
        evidence="ERROR: something failed",
    )
    base.update(overrides)
    return Patch(**base)


def _minimal_context(**overrides) -> FailureContext:
    base: dict = dict(
        primary_cause="python2-syntax",
        signals=(Signal(cause="python2-syntax"),),
        log_text="SyntaxError: invalid syntax",
        failure_fingerprint="abc123",
    )
    base.update(overrides)
    return FailureContext(**base)


# ---------------------------------------------------------------------------
# FileEdit — replace_text
# ---------------------------------------------------------------------------

class TestReplaceText:
    def test_valid(self):
        e = FileEdit(kind="replace_text", path="f.py", old="a", new="b")
        assert e.old == "a"
        assert e.new == "b"
        assert e.count == 1

    def test_missing_old_rejected(self):
        with pytest.raises(ValidationError, match="old"):
            FileEdit(kind="replace_text", path="f.py", new="b")

    def test_missing_new_rejected(self):
        with pytest.raises(ValidationError, match="new"):
            FileEdit(kind="replace_text", path="f.py", old="a")

    def test_count_zero_rejected(self):
        with pytest.raises(ValidationError, match="count"):
            _replace({"count": 0})

    def test_count_negative_rejected(self):
        with pytest.raises(ValidationError, match="count"):
            _replace({"count": -1})

    def test_count_one_accepted(self):
        e = _replace({"count": 1})
        assert e.count == 1

    def test_count_many_accepted(self):
        e = _replace({"count": 10})
        assert e.count == 10

    def test_frozen(self):
        e = _replace({})
        with pytest.raises(ValidationError):
            e.old = "other"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# FileEdit — delete_lines
# ---------------------------------------------------------------------------

class TestDeleteLines:
    def test_valid(self):
        e = FileEdit(kind="delete_lines", path="f.py", start=2, end=5)
        assert e.start == 2
        assert e.end == 5

    def test_missing_start_rejected(self):
        with pytest.raises(ValidationError, match="start"):
            FileEdit(kind="delete_lines", path="f.py", end=5)

    def test_missing_end_rejected(self):
        with pytest.raises(ValidationError, match="end"):
            FileEdit(kind="delete_lines", path="f.py", start=1)

    def test_start_zero_rejected(self):
        with pytest.raises(ValidationError, match="start"):
            _delete_lines({"start": 0})

    def test_start_negative_rejected(self):
        with pytest.raises(ValidationError, match="start"):
            _delete_lines({"start": -1})

    def test_end_zero_rejected(self):
        with pytest.raises(ValidationError, match="end"):
            _delete_lines({"end": 0})

    def test_end_negative_rejected(self):
        with pytest.raises(ValidationError, match="end"):
            _delete_lines({"end": -1})

    def test_start_greater_than_end_rejected(self):
        with pytest.raises(ValidationError, match="start"):
            _delete_lines({"start": 5, "end": 3})

    def test_start_equals_end_accepted(self):
        e = _delete_lines({"start": 4, "end": 4})
        assert e.start == e.end == 4

    def test_start_less_than_end_accepted(self):
        e = _delete_lines({"start": 1, "end": 100})
        assert e.start == 1
        assert e.end == 100

    def test_frozen(self):
        e = _delete_lines({})
        with pytest.raises(ValidationError):
            e.start = 99  # type: ignore[misc]


# ---------------------------------------------------------------------------
# FileEdit — write_file
# ---------------------------------------------------------------------------

class TestWriteFile:
    def test_valid(self):
        e = FileEdit(kind="write_file", path="new.py", content="print('hi')\n")
        assert e.content == "print('hi')\n"

    def test_missing_content_rejected(self):
        with pytest.raises(ValidationError, match="content"):
            FileEdit(kind="write_file", path="new.py")

    def test_empty_content_accepted(self):
        e = FileEdit(kind="write_file", path="empty.py", content="")
        assert e.content == ""

    def test_frozen(self):
        e = _write_file({})
        with pytest.raises(ValidationError):
            e.content = "changed"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# FileEdit — delete_file
# ---------------------------------------------------------------------------

class TestDeleteFile:
    def test_valid(self):
        e = FileEdit(kind="delete_file", path="old.py")
        assert e.kind == "delete_file"
        assert e.old is None
        assert e.content is None

    def test_frozen(self):
        e = FileEdit(kind="delete_file", path="old.py")
        with pytest.raises(ValidationError):
            e.path = "other.py"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# EnvChanges
# ---------------------------------------------------------------------------

class TestEnvChanges:
    def test_defaults(self):
        env = EnvChanges()
        assert env.pip_preinstall == ()
        assert env.pip_flags == ()

    def test_construction(self):
        env = EnvChanges(pip_preinstall=("setuptools", "wheel"), pip_flags=("--no-build-isolation",))
        assert "setuptools" in env.pip_preinstall
        assert "--no-build-isolation" in env.pip_flags

    def test_frozen(self):
        env = EnvChanges()
        with pytest.raises(ValidationError):
            env.pip_preinstall = ("x",)  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Patch
# ---------------------------------------------------------------------------

class TestPatch:
    def test_fingerprint_auto_computed(self):
        p = _minimal_patch()
        assert len(p.fingerprint) == 64  # sha256 hex

    def test_fingerprint_stable(self):
        p1 = _minimal_patch()
        p2 = _minimal_patch()
        assert p1.fingerprint == p2.fingerprint

    def test_fingerprint_matches_helper(self):
        p = _minimal_patch(
            file_edits=(FileEdit(kind="delete_file", path="x.py"),),
            env=EnvChanges(pip_preinstall=("setuptools",)),
        )
        expected = patch_fingerprint(p.file_edits, p.env)
        assert p.fingerprint == expected

    def test_valid_supplied_fingerprint_accepted(self):
        env = EnvChanges()
        edits: tuple[FileEdit, ...] = ()
        fp = patch_fingerprint(edits, env)
        p = Patch(
            fixer_id="f",
            description="d",
            evidence="e",
            file_edits=edits,
            env=env,
            fingerprint=fp,
        )
        assert p.fingerprint == fp

    def test_wrong_supplied_fingerprint_rejected(self):
        with pytest.raises(ValidationError, match="fingerprint"):
            Patch(
                fixer_id="f",
                description="d",
                evidence="e",
                fingerprint="0" * 64,
            )

    def test_frozen(self):
        p = _minimal_patch()
        with pytest.raises(ValidationError):
            p.fixer_id = "other"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# FailureContext
# ---------------------------------------------------------------------------

class TestFailureContext:
    def test_valid(self):
        ctx = _minimal_context()
        assert ctx.primary_cause == "python2-syntax"
        assert len(ctx.signals) == 1

    def test_no_signals_accepted(self):
        ctx = _minimal_context(signals=())
        assert ctx.signals == ()

    def test_no_install_manifest(self):
        ctx = _minimal_context(install_manifest=None)
        assert ctx.install_manifest is None

    def test_with_install_manifest(self):
        ctx = _minimal_context(install_manifest="requirements.txt")
        assert ctx.install_manifest == "requirements.txt"

    def test_frozen(self):
        ctx = _minimal_context()
        with pytest.raises(ValidationError):
            ctx.primary_cause = "other"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Fixer protocol structural check
# ---------------------------------------------------------------------------

class TestFixerProtocol:
    def test_concrete_fixer_satisfies_protocol(self):
        """A class with the right interface passes isinstance(x, Fixer)."""

        class DummyFixer:
            @property
            def id(self) -> str:
                return "dummy"

            def matches(self, failure: FailureContext) -> bool:
                return False

            def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
                return None

        assert isinstance(DummyFixer(), Fixer)

    def test_incomplete_fixer_does_not_satisfy_protocol(self):
        class BadFixer:
            # missing matches and plan
            @property
            def id(self) -> str:
                return "bad"

        assert not isinstance(BadFixer(), Fixer)


# ---------------------------------------------------------------------------
# Hypothesis: fingerprint stability and sensitivity
# ---------------------------------------------------------------------------

# Strategy for a valid relative path
_path_st = st.from_regex(r"[a-z][a-z0-9_]{0,8}\.py", fullmatch=True)

# Strategy for replace_text edits
_replace_text_st = st.builds(
    FileEdit,
    kind=st.just("replace_text"),
    path=_path_st,
    old=st.text(min_size=1, max_size=20),
    new=st.text(min_size=0, max_size=20),
    count=st.integers(min_value=1, max_value=5),
)

# Strategy for delete_lines edits
_delete_lines_st = st.builds(
    lambda path, start, length: FileEdit(
        kind="delete_lines", path=path, start=start, end=start + length
    ),
    path=_path_st,
    start=st.integers(min_value=1, max_value=100),
    length=st.integers(min_value=0, max_value=50),
)

# Strategy for write_file edits
_write_file_st = st.builds(
    FileEdit,
    kind=st.just("write_file"),
    path=_path_st,
    content=st.text(min_size=0, max_size=50),
)

# Combined edit strategy
_edit_st = st.one_of(_replace_text_st, _delete_lines_st, _write_file_st)

_env_st = st.builds(
    EnvChanges,
    pip_preinstall=st.lists(
        st.from_regex(r"[a-z][a-z0-9_-]{0,15}", fullmatch=True), max_size=3
    ).map(tuple),
    pip_flags=st.sampled_from([(), ("--no-build-isolation",), ("--prefer-binary",)]),
)


@given(edits=st.lists(_edit_st, max_size=4).map(tuple), env=_env_st)
@settings(max_examples=200)
def test_fingerprint_stable_across_reconstruction(
    edits: tuple[FileEdit, ...], env: EnvChanges
) -> None:
    """Same edits and env must always produce the same fingerprint."""
    fp1 = patch_fingerprint(edits, env)
    # Reconstruct each edit from its dict to ensure it's truly re-built
    rebuilt = tuple(FileEdit(**e.model_dump()) for e in edits)
    fp2 = patch_fingerprint(rebuilt, EnvChanges(**env.model_dump()))
    assert fp1 == fp2, f"Fingerprint changed on re-construction:\n  {fp1}\n  {fp2}"


@given(
    edits=st.lists(_edit_st, min_size=1, max_size=4).map(tuple),
    env=_env_st,
    new_path=_path_st,
)
@settings(max_examples=200)
def test_fingerprint_changes_when_edit_path_changes(
    edits: tuple[FileEdit, ...],
    env: EnvChanges,
    new_path: str,
) -> None:
    """Changing a path in any edit must change the fingerprint (unless the new path
    happens to equal the old one — in that case the test is a no-op)."""
    fp_original = patch_fingerprint(edits, env)

    # Mutate the first edit's path
    first = edits[0]
    if first.path == new_path:
        return  # trivially the same; skip this example

    mutated_dict = {**first.model_dump(exclude_none=False)}
    mutated_dict["path"] = new_path
    mutated_first = FileEdit(**{k: v for k, v in mutated_dict.items() if v is not None or k in ("old", "new", "content", "start", "end")})
    new_edits = (mutated_first,) + edits[1:]

    fp_mutated = patch_fingerprint(new_edits, env)
    assert fp_original != fp_mutated, (
        f"Fingerprint did not change when path changed from {first.path!r} to {new_path!r}"
    )
