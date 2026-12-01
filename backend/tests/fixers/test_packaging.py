"""Tests for modernize-packaging (Fixers task 7 and 7.1)."""
from __future__ import annotations

import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.apply import apply_patch
from app.fixers.base import FailureContext, Fixer
from app.fixers.packaging import (
    ModernizePackaging,
    _scan_args,
    modernize_setup,
    project_name,
    remove_2to3_kwargs,
)

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"
REPOS = Path(__file__).parent.parent / "fixtures" / "repos"

OWN_LOG = (
    "Processing /work\n"
    "Collecting dep (from mything==1.0)\n"
    "  error in mything setup command: use_2to3 is invalid.\n"
)


def ctx(log: str, cause: str = "packaging-breakage") -> FailureContext:
    return FailureContext(primary_cause=cause, log_text=log, failure_fingerprint="fp")


def make_ws(tmp_path: Path, source: str) -> Path:
    (tmp_path / "setup.py").write_bytes(source.encode("utf-8"))
    return tmp_path


def run(tmp_path: Path, source: str, log: str = OWN_LOG) -> str | None:
    """Plan + apply; return the new setup.py text, or None if no patch."""
    ws = make_ws(tmp_path, source)
    patch = ModernizePackaging().plan(ws, ctx(log))
    if patch is None:
        return None
    apply_patch(ws, patch)
    return (ws / "setup.py").read_bytes().decode("utf-8")


# ---------------------------------------------------------------------------
# Source transformations
# ---------------------------------------------------------------------------


def test_single_line() -> None:
    src = "setup(name='x', use_2to3=True, version='1')\n"
    assert remove_2to3_kwargs(src) == "setup(name='x', version='1')\n"
    assert remove_2to3_kwargs("setup(name='x', version='1', use_2to3=False)\n") == (
        "setup(name='x', version='1')\n"
    )
    assert remove_2to3_kwargs("setup(use_2to3=True)\n") == "setup()\n"


def test_multi_line_removes_whole_line() -> None:
    src = "setup(\n    name='x',\n    use_2to3=True,  # py3\n    version='1',\n)\n"
    assert remove_2to3_kwargs(src) == "setup(\n    name='x',\n    version='1',\n)\n"


def test_trailing_comma_and_last_argument() -> None:
    assert remove_2to3_kwargs("setup(\n    name='x',\n    use_2to3=True,\n)\n") == (
        "setup(\n    name='x',\n)\n"
    )
    assert remove_2to3_kwargs("setup(\n    name='x',\n    use_2to3=True\n)\n") == "setup(\n    name='x'\n)\n"
    assert remove_2to3_kwargs("setup(name='x', use_2to3=True,)\n") == "setup(name='x',)\n"


def test_both_kwargs_and_complex_values() -> None:
    src = (
        "setup(\n"
        "    name='x',\n"
        "    use_2to3=True,\n"
        "    use_2to3_fixers=['a.fixes', 'b, c'],\n"
        "    use_2to3_exclude_fixers=['d'],\n"
        "    description='use_2to3=True, really (not)',\n"
        ")\n"
    )
    expected = (
        "setup(\n"
        "    name='x',\n"
        "    use_2to3_exclude_fixers=['d'],\n"
        "    description='use_2to3=True, really (not)',\n"
        ")\n"
    )
    assert remove_2to3_kwargs(src) == expected
    assert remove_2to3_kwargs("setup(a=1, use_2to3=True, use_2to3_fixers=['x'])") == "setup(a=1)"
    assert remove_2to3_kwargs("setup(use_2to3_fixers=['x'], use_2to3=True)") == "setup()"


def test_expression_value_and_nested_calls() -> None:
    src = "setup(name='x', use_2to3=sys.version_info >= (3, 0), packages=find_packages(exclude=['t']))\n"
    assert remove_2to3_kwargs(src) == "setup(name='x', packages=find_packages(exclude=['t']))\n"


def test_no_kwargs_and_lookalikes_unchanged() -> None:
    for src in (
        "setup(name='x')\n",
        "extra = dict(use_2to3=True)\nsetup(name='x', **extra)\n",
        "# setup(use_2to3=True)\nsetup(name='x')\n",
        "def setup(use_2to3=True):\n    pass\n",
        "my_setup(use_2to3=True)\n",
        "setup(name='x', use_2to3_exclude=1)\n",
    ):
        assert remove_2to3_kwargs(src) == src, src


def test_python2_syntax_does_not_matter() -> None:
    src = "import sys\nprint 'building'\nexec 'x' in {}\nsetup(name='x',\n      use_2to3=True)\n"
    assert remove_2to3_kwargs(src) == "import sys\nprint 'building'\nexec 'x' in {}\nsetup(name='x')\n"


def test_setuptools_prefixed_call_and_unterminated_input() -> None:
    assert remove_2to3_kwargs("setuptools.setup(a=1, use_2to3=True)") == "setuptools.setup(a=1)"
    broken = "setup(a=1, use_2to3=True"
    assert remove_2to3_kwargs(broken) == broken


def test_distutils_import_replaced() -> None:
    assert modernize_setup("from distutils.core import setup\n") == "from setuptools import setup\n"
    assert modernize_setup("try:\n    from distutils.core import setup  # old\n") == (
        "try:\n    from setuptools import setup  # old\n"
    )
    other = "from distutils.core import setup, Extension\nfrom distutils.core import setup_helpers\n"
    assert modernize_setup(other) == other


# ---------------------------------------------------------------------------
# Fixer
# ---------------------------------------------------------------------------


def test_protocol_matches() -> None:
    fixer = ModernizePackaging()
    assert isinstance(fixer, Fixer) and fixer.id == "modernize-packaging"
    assert fixer.matches(ctx(OWN_LOG))
    assert fixer.matches(ctx("ValueError: use_2to3 is invalid"))  # no 'error in': own build
    assert fixer.matches(ctx("error in mything setup command: x"))  # own name unknown: decided in plan
    assert not fixer.matches(ctx(OWN_LOG, cause="native-build-failure"))
    assert not fixer.matches(ctx("nothing relevant"))


def test_dependency_failure_is_not_ours() -> None:
    log = (LOGS / "django-userena.log").read_text(encoding="utf-8", errors="replace")
    assert "error in django-guardian setup command" in log
    assert not ModernizePackaging().matches(ctx(log))


def test_real_userena_setup_has_nothing_to_change(tmp_path: Path) -> None:
    source = (REPOS / "django-userena" / "setup.py").read_bytes().decode("utf-8")
    assert run(tmp_path, source) is None


def test_plan_applies_both_changes_crlf_preserved_and_idempotent(tmp_path: Path) -> None:
    src = (
        "from distutils.core import setup\r\n"
        "\r\n"
        "setup(\r\n"
        "    name='mything',\r\n"
        "    version='1.0',  # keep\r\n"
        "    use_2to3=True,\r\n"
        "    use_2to3_fixers=['mything.fixes'],\r\n"
        "    packages=['mything'],\r\n"
        ")\r\n"
    )
    ws = make_ws(tmp_path, src)
    fixer = ModernizePackaging()
    patch = fixer.plan(ws, ctx(OWN_LOG))
    assert patch is not None and patch.env.pip_preinstall == ()
    assert [e.path for e in patch.file_edits] == ["setup.py"]
    apply_patch(ws, patch)
    new = (ws / "setup.py").read_bytes().decode("utf-8")
    assert new == (
        "from setuptools import setup\r\n"
        "\r\n"
        "setup(\r\n"
        "    name='mything',\r\n"
        "    version='1.0',  # keep\r\n"
        "    packages=['mything'],\r\n"
        ")\r\n"
    )
    assert "\n" not in new.replace("\r\n", "")
    assert fixer.plan(ws, ctx(OWN_LOG)) is None


def test_unknown_origin_requires_matching_setup_name(tmp_path: Path) -> None:
    log = "error in mything setup command: use_2to3 is invalid."
    src = "setup(name='My_Thing', use_2to3=True)\n"
    assert run(tmp_path, src, log) is None  # name differs ('mything' vs 'my-thing'? normalized: my-thing)
    src2 = "setup(name='MyThing', use_2to3=True)\n"
    other = tmp_path / "b"
    other.mkdir()
    assert run(other, src2, log) == "setup(name='MyThing')\n"


def test_missing_or_non_utf8_setup_returns_none(tmp_path: Path) -> None:
    assert ModernizePackaging().plan(tmp_path, ctx(OWN_LOG)) is None
    (tmp_path / "setup.py").write_bytes(b"\xff\xfe setup(use_2to3=True)")
    assert ModernizePackaging().plan(tmp_path, ctx(OWN_LOG)) is None


def test_project_name() -> None:
    assert project_name("setup(version='1', name=\"abc\")") == "abc"
    assert project_name("setup(name=NAME)") is None


# ---------------------------------------------------------------------------
# Property: other keyword arguments are never changed
# ---------------------------------------------------------------------------

_others = st.sampled_from(
    [
        "name='x'",
        "version=\"1.0, beta\"",
        "install_requires=['a>=1', 'b, c', \"d(e)\"]",
        "packages=find_packages(exclude=['t', 'u'])",
        "description='use_2to3=True, really'",
        "zip_safe=False",
        "extras={'a': ['b'], 'c': (1, 2)}",
        "long_description=open('README').read()",
        "classifiers=['A :: B', 'C']",
    ]
)
_removed = st.sampled_from(
    ["use_2to3=True", "use_2to3=False", "use_2to3_fixers=['a.b', 'c']", "use_2to3 = sys.version_info >= (3,)"]
)


@st.composite
def _calls(draw: st.DrawFn) -> tuple[str, list[str]]:
    others = draw(st.lists(_others, max_size=6, unique=True))
    removed = draw(st.lists(_removed, max_size=3, unique_by=lambda r: r.split("=")[0].strip()))
    items = list(others)
    for r in removed:
        items.insert(draw(st.integers(0, len(items))), r)
    eol = draw(st.sampled_from(["\n", "\r\n"]))
    multiline = draw(st.booleans())
    trailing = draw(st.booleans())
    comment = draw(st.sampled_from(["", "  # note"]))
    if multiline:
        body = "".join(f"    {item},{comment}{eol}" for item in items)
        if not trailing and items:
            body = body[: -len(f",{comment}{eol}")] + eol
        call = f"setup({eol}{body})"
    else:
        call = "setup(" + ", ".join(items) + ("," if trailing and items else "") + ")"
    source = f"from setuptools import setup{eol}{call}{eol}"
    return source, others


def _arg_texts(text: str) -> list[str]:
    start = text.index("setup(", text.index("\n")) + len("setup(") - 1
    args = _scan_args(text, start)
    assert args is not None
    return [text[a.first : a.last_end] for a in args if a.first >= 0]


@settings(max_examples=300, deadline=None)
@given(case=_calls())
def test_property_other_kwargs_unchanged(case: tuple[str, list[str]]) -> None:
    source, others = case
    result = remove_2to3_kwargs(source)
    assert "use_2to3" not in "".join(_arg_texts(result)).replace("description='use_2to3=True, really'", "")
    assert _arg_texts(result) == others
    assert remove_2to3_kwargs(result) == result  # idempotent
    assert result.startswith("from setuptools import setup")
    if "\r\n" in source:
        assert "\n" not in result.replace("\r\n", "")
