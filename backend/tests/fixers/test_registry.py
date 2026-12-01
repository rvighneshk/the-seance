"""Tests for backend/app/fixers/registry.py (Fixers task 4 and 4.1)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.base import FailureContext, Fixer, Patch
from app.fixers.registry import (
    HELPER_HINTS,
    HINT_ALIASES,
    LLM_FIXER_ID,
    UNSUPPORTED_HINTS,
    Registry,
    SkippedHint,
)

DETERMINISTIC_IDS = [
    "replace-vcs-dep",
    "preinstall-build-dep",
    "swap-binary-wheel",
    "relax-pins",
    "rename-package",
    "py2to3",
    "modernize-packaging",
]


class FakeFixer:
    def __init__(self, fixer_id: str, matches: bool = True) -> None:
        self._id = fixer_id
        self._matches = matches
        self.match_calls = 0

    @property
    def id(self) -> str:
        return self._id

    def matches(self, failure: FailureContext) -> bool:
        self.match_calls += 1
        return self._matches

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        return None


def _failure(hints: tuple[str, ...] = (), fingerprint: str = "fp1") -> FailureContext:
    return FailureContext(
        primary_cause="x",
        log_text="log",
        failure_fingerprint=fingerprint,
        fixer_hints=hints,
    )


def _registry(*ids: str, **flags: bool) -> Registry:
    return Registry(FakeFixer(i, flags.get(i.replace("-", "_"), True)) for i in ids)


# ---------------------------------------------------------------------------
# alias table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "hint,fixer_id",
    [
        ("replace-vcs-dep", "replace-vcs-dep"),
        ("preinstall-build-dep", "preinstall-build-dep"),
        ("shim-distutils", "preinstall-build-dep"),
        ("bump-setuptools", "preinstall-build-dep"),
        ("swap-binary-wheel", "swap-binary-wheel"),
        ("relax-pins", "relax-pins"),
        ("rename-package", "rename-package"),
        ("drop-invalid-spec", "relax-pins"),
        ("bump-dependency", "relax-pins"),
        ("py2to3", "py2to3"),
        ("fix-octal", "py2to3"),
        ("modernize-packaging", "modernize-packaging"),
    ],
)
def test_every_alias_selects_its_fixer(hint: str, fixer_id: str) -> None:
    assert HINT_ALIASES[hint] == fixer_id
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure((hint,)), set())
    assert sel.fixer is not None and sel.fixer.id == fixer_id
    assert sel.skipped_hints == ()


def test_alias_table_has_exactly_the_designed_entries() -> None:
    assert len(HINT_ALIASES) == 12
    assert set(HINT_ALIASES.values()) == set(DETERMINISTIC_IDS)
    assert UNSUPPORTED_HINTS == {"apt-deps"}
    assert HELPER_HINTS == {"registry-lookup"}
    assert not (set(HINT_ALIASES) & (UNSUPPORTED_HINTS | HELPER_HINTS))


def test_apt_deps_is_reported_as_unsupported_and_never_selected() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure(("apt-deps",)), set())
    assert sel.fixer is None
    assert sel.skipped_hints == (SkippedHint("apt-deps", "unsupported"),)


def test_registry_lookup_is_a_helper_not_a_fixer() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    assert "registry-lookup" not in reg
    sel = reg.next_fixer(_failure(("registry-lookup", "relax-pins")), set())
    assert sel.fixer is not None and sel.fixer.id == "relax-pins"
    assert sel.skipped_hints == (SkippedHint("registry-lookup", "helper"),)


def test_unknown_hints_reported_and_skipped_in_order() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure(("bogus", "py2to3", "other", "bogus")), set())
    assert sel.fixer is not None and sel.fixer.id == "py2to3"
    assert sel.skipped_hints == (SkippedHint("bogus", "unknown"), SkippedHint("other", "unknown"))
    assert sel.unknown_hints == ("bogus", "other")


def test_alias_to_unregistered_fixer_is_reported() -> None:
    reg = _registry("relax-pins")
    sel = reg.next_fixer(_failure(("py2to3", "relax-pins")), set())
    assert sel.fixer is not None and sel.fixer.id == "relax-pins"
    assert sel.skipped_hints == (SkippedHint("py2to3", "unregistered"),)


def test_no_hints_returns_none() -> None:
    sel = _registry(*DETERMINISTIC_IDS).next_fixer(_failure(()), set())
    assert sel.fixer is None and sel.skipped_hints == ()


# ---------------------------------------------------------------------------
# selection order, matching, tried
# ---------------------------------------------------------------------------


def test_first_matching_in_hint_order_wins() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure(("relax-pins", "py2to3")), set())
    assert sel.fixer is not None and sel.fixer.id == "relax-pins"


def test_non_matching_fixer_is_skipped() -> None:
    reg = Registry([FakeFixer("relax-pins", matches=False), FakeFixer("py2to3")])
    sel = reg.next_fixer(_failure(("relax-pins", "py2to3")), set())
    assert sel.fixer is not None and sel.fixer.id == "py2to3"


def test_tried_pair_is_skipped() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    f = _failure(("relax-pins", "py2to3"))
    sel = reg.next_fixer(f, {("relax-pins", "fp1")})
    assert sel.fixer is not None and sel.fixer.id == "py2to3"


def test_tried_pair_for_a_different_failure_does_not_block() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure(("relax-pins",), "fp2"), {("relax-pins", "fp1")})
    assert sel.fixer is not None and sel.fixer.id == "relax-pins"


def test_all_tried_returns_none() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    sel = reg.next_fixer(_failure(("relax-pins",)), {("relax-pins", "fp1")})
    assert sel.fixer is None


def test_duplicate_hints_mapping_to_one_fixer_are_checked_once() -> None:
    fixer = FakeFixer("preinstall-build-dep")
    reg = Registry([fixer])
    reg.next_fixer(_failure(("shim-distutils", "bump-setuptools", "preinstall-build-dep")), {("preinstall-build-dep", "fp1")})
    assert fixer.match_calls == 0  # tried pair is checked before matches()


def test_tried_pair_does_not_call_matches() -> None:
    fixer = FakeFixer("relax-pins")
    Registry([fixer]).next_fixer(_failure(("relax-pins",)), {("relax-pins", "fp1")})
    assert fixer.match_calls == 0


# ---------------------------------------------------------------------------
# llm-patch
# ---------------------------------------------------------------------------


def test_llm_offered_last_when_enabled() -> None:
    reg = _registry(*DETERMINISTIC_IDS, LLM_FIXER_ID)
    f = _failure(("relax-pins",))
    first = reg.next_fixer(f, set(), llm_enabled=True)
    assert first.fixer is not None and first.fixer.id == "relax-pins"
    second = reg.next_fixer(f, {("relax-pins", "fp1")}, llm_enabled=True)
    assert second.fixer is not None and second.fixer.id == LLM_FIXER_ID


def test_llm_offered_when_no_hints_resolve() -> None:
    reg = _registry(*DETERMINISTIC_IDS, LLM_FIXER_ID)
    sel = reg.next_fixer(_failure(("bogus",)), set(), llm_enabled=True)
    assert sel.fixer is not None and sel.fixer.id == LLM_FIXER_ID
    assert sel.unknown_hints == ("bogus",)


def test_llm_not_offered_when_disabled() -> None:
    reg = _registry(*DETERMINISTIC_IDS, LLM_FIXER_ID)
    assert reg.next_fixer(_failure(()), set(), llm_enabled=False).fixer is None
    assert reg.next_fixer(_failure(()), set()).fixer is None


def test_llm_not_offered_when_not_registered() -> None:
    reg = _registry(*DETERMINISTIC_IDS)
    assert reg.next_fixer(_failure(()), set(), llm_enabled=True).fixer is None


def test_llm_not_offered_twice_for_same_failure() -> None:
    reg = _registry(LLM_FIXER_ID)
    sel = reg.next_fixer(_failure(()), {(LLM_FIXER_ID, "fp1")}, llm_enabled=True)
    assert sel.fixer is None


def test_llm_hint_cannot_bypass_the_enable_flag() -> None:
    reg = _registry(LLM_FIXER_ID)
    sel = reg.next_fixer(_failure((LLM_FIXER_ID,)), set(), llm_enabled=False)
    assert sel.fixer is None
    assert sel.skipped_hints == (SkippedHint(LLM_FIXER_ID, "unknown"),)


def test_llm_that_does_not_match_is_skipped() -> None:
    reg = Registry([FakeFixer(LLM_FIXER_ID, matches=False)])
    assert reg.next_fixer(_failure(()), set(), llm_enabled=True).fixer is None


# ---------------------------------------------------------------------------
# registry container
# ---------------------------------------------------------------------------


def test_registry_holds_fixers_by_id() -> None:
    reg = _registry("relax-pins", "py2to3")
    assert reg.ids == ("relax-pins", "py2to3") and len(reg) == 2
    assert reg.get("py2to3") is not None and reg.get("nope") is None
    assert "relax-pins" in reg


def test_duplicate_registration_rejected() -> None:
    reg = _registry("relax-pins")
    with pytest.raises(ValueError):
        reg.register(FakeFixer("relax-pins"))


def test_fake_fixer_satisfies_protocol() -> None:
    assert isinstance(FakeFixer("x"), Fixer)


# ---------------------------------------------------------------------------
# Hypothesis properties
# ---------------------------------------------------------------------------

_ALL_HINTS = sorted(HINT_ALIASES) + sorted(UNSUPPORTED_HINTS | HELPER_HINTS) + ["bogus", LLM_FIXER_ID]
_FIXER_POOL = DETERMINISTIC_IDS + [LLM_FIXER_ID]


@st.composite
def _scenario(draw):  # type: ignore[no-untyped-def]
    ids = draw(st.lists(st.sampled_from(_FIXER_POOL), unique=True, max_size=len(_FIXER_POOL)))
    matches = {i: draw(st.booleans()) for i in ids}
    hints = tuple(draw(st.lists(st.sampled_from(_ALL_HINTS), max_size=10)))
    fps = draw(st.sampled_from(["fp1", "fp2"]))
    tried = draw(
        st.sets(st.tuples(st.sampled_from(_FIXER_POOL + ["ghost"]), st.sampled_from(["fp1", "fp2"])), max_size=8)
    )
    llm = draw(st.booleans())
    return ids, matches, hints, fps, tried, llm


@given(_scenario())
@settings(max_examples=300, deadline=None)
def test_property_never_returns_a_tried_pair(s) -> None:  # type: ignore[no-untyped-def]
    ids, matches, hints, fp, tried, llm = s
    reg = Registry(FakeFixer(i, matches[i]) for i in ids)
    sel = reg.next_fixer(_failure(hints, fp), tried, llm)
    if sel.fixer is not None:
        assert (sel.fixer.id, fp) not in tried
        assert matches[sel.fixer.id]
        assert sel.fixer.id in ids
        if sel.fixer.id == LLM_FIXER_ID:
            assert llm
    # nothing is silently lost: every hint is either resolved or reported
    reported = {sk.hint for sk in sel.skipped_hints}
    for h in hints:
        assert h in HINT_ALIASES and HINT_ALIASES[h] in ids or h in reported


@given(_scenario())
@settings(max_examples=300, deadline=None)
def test_property_loop_terminates_within_number_of_fixers(s) -> None:  # type: ignore[no-untyped-def]
    ids, matches, hints, fp, _tried, llm = s
    reg = Registry(FakeFixer(i, matches[i]) for i in ids)
    failure = _failure(hints, fp)
    tried: set[tuple[str, str]] = set()
    calls = 0
    while True:
        sel = reg.next_fixer(failure, tried, llm)
        calls += 1
        if sel.fixer is None:
            break
        pair = (sel.fixer.id, fp)
        assert pair not in tried
        tried.add(pair)
        assert calls <= len(reg)
    assert calls <= len(reg) + 1  # at most one call per fixer, plus the final None
    assert len(tried) <= len(reg)


@given(_scenario())
@settings(max_examples=200, deadline=None)
def test_property_deterministic_fixers_always_precede_llm(s) -> None:  # type: ignore[no-untyped-def]
    ids, matches, hints, fp, _tried, _ = s
    reg = Registry(FakeFixer(i, matches[i]) for i in ids)
    failure = _failure(hints, fp)
    tried: set[tuple[str, str]] = set()
    order: list[str] = []
    while (sel := reg.next_fixer(failure, tried, True)).fixer is not None:
        order.append(sel.fixer.id)
        tried.add((sel.fixer.id, fp))
    if LLM_FIXER_ID in order:
        assert order[-1] == LLM_FIXER_ID and order.count(LLM_FIXER_ID) == 1
