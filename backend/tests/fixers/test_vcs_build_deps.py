"""Tests for replace-vcs-dep and preinstall-build-dep (Fixers task 5 and 5.1)."""
from __future__ import annotations

import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.apply import apply_patch
from app.fixers.base import FailureContext, Fixer, is_strict_requirement
from app.fixers.build_deps import IMPORT_TO_PYPI, PreinstallBuildDep
from app.fixers.vcs import ReplaceVcsDep

FIXTURES = Path(__file__).parent.parent / "fixtures"
REPOS = FIXTURES / "repos"
LOGS = FIXTURES / "logs"


def ctx(cause: str, log: str = "", manifest: str | None = "requirements.txt") -> FailureContext:
    return FailureContext(
        primary_cause=cause, log_text=log, install_manifest=manifest, failure_fingerprint="fp"
    )


def _workspace(tmp_path: Path, content: str | bytes, name: str = "requirements.txt") -> Path:
    data = content.encode("utf-8") if isinstance(content, str) else content
    (tmp_path / name).write_bytes(data)
    return tmp_path


def _plan_and_apply(ws: Path, failure: FailureContext) -> str | None:
    patch = ReplaceVcsDep().plan(ws, failure)
    if patch is None:
        return None
    apply_patch(ws, patch)
    return (ws / "requirements.txt").read_bytes().decode("utf-8")


# ---------------------------------------------------------------------------
# replace-vcs-dep
# ---------------------------------------------------------------------------


def test_protocol_and_matches() -> None:
    assert isinstance(ReplaceVcsDep(), Fixer)
    assert isinstance(PreinstallBuildDep(), Fixer)
    assert ReplaceVcsDep().id == "replace-vcs-dep"
    assert PreinstallBuildDep().id == "preinstall-build-dep"
    assert ReplaceVcsDep().matches(ctx("dead-vcs-dependency"))
    assert not ReplaceVcsDep().matches(ctx("python2-syntax"))
    for cause in ("undeclared-build-dependency", "removed-stdlib"):
        assert PreinstallBuildDep().matches(ctx(cause))
    assert not PreinstallBuildDep().matches(ctx("dead-vcs-dependency"))


def test_open_data_catalog_hg_line_replaced_and_idempotent(tmp_path: Path) -> None:
    original = (REPOS / "open-data-catalog" / "requirements.txt").read_bytes().decode("utf-8")
    ws = _workspace(tmp_path, original)
    failure = ctx("dead-vcs-dependency")

    fixer = ReplaceVcsDep()
    patch = fixer.plan(ws, failure)
    assert patch is not None
    assert patch.env.pip_preinstall == ()
    assert [e.path for e in patch.file_edits] == ["requirements.txt"]
    assert "hg+https://bitbucket.org/ubernostrum/django-registration" in patch.description

    new_text = _plan_and_apply(ws, failure)
    expected = original.replace(
        "hg+https://bitbucket.org/ubernostrum/django-registration#egg=django-registration\r\n",
        "django-registration\r\n",
    )
    assert expected != original
    assert new_text == expected
    assert "\r\n" in new_text and "\n" not in new_text.replace("\r\n", "")
    # Planning again on the result returns None.
    assert fixer.plan(ws, failure) is None


def test_git_scheme_rewritten_github_only(tmp_path: Path) -> None:
    text = (
        "# deps\n"
        "git://github.com/a/b.git#egg=b  # keep me\n"
        "-e git://github.com/c/d.git#egg=d\n"
        "git+git://github.com/e/f.git#egg=f\n"
        "git://example.com/x/y.git#egg=y\n"
        "requests==2.0\n"
    )
    ws = _workspace(tmp_path, text)
    new_text = _plan_and_apply(ws, ctx("dead-vcs-dependency"))
    assert new_text == (
        "# deps\n"
        "git+https://github.com/a/b.git#egg=b  # keep me\n"
        "-e git+https://github.com/c/d.git#egg=d\n"
        "git+https://github.com/e/f.git#egg=f\n"
        "git://example.com/x/y.git#egg=y\n"
        "requests==2.0\n"
    )
    assert ReplaceVcsDep().plan(ws, ctx("dead-vcs-dependency")) is None


def test_hg_without_egg_uses_repo_name_and_keeps_comment_marker(tmp_path: Path) -> None:
    text = "-e hg+https://bitbucket.org/foo/bar-baz ; python_version < '3'  # why\nother==1"
    ws = _workspace(tmp_path, text)
    new_text = _plan_and_apply(ws, ctx("dead-vcs-dependency"))
    assert new_text == "bar-baz ; python_version < '3'  # why\nother==1"


def test_bitbucket_git_and_at_form_replaced(tmp_path: Path) -> None:
    text = "git+https://bitbucket.org/x/proj.git\nname @ hg+https://bitbucket.org/x/other\n"
    ws = _workspace(tmp_path, text)
    assert _plan_and_apply(ws, ctx("dead-vcs-dependency")) == "proj\nname\n"


def test_nothing_to_fix_returns_none(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "Django==1.5\ngit+https://github.com/a/b.git#egg=b\n")
    assert ReplaceVcsDep().plan(ws, ctx("dead-vcs-dependency")) is None


def test_missing_or_unsafe_manifest_returns_none(tmp_path: Path) -> None:
    assert ReplaceVcsDep().plan(tmp_path, ctx("dead-vcs-dependency")) is None
    assert ReplaceVcsDep().plan(tmp_path, ctx("dead-vcs-dependency", manifest="../x.txt")) is None


def test_invalid_egg_name_is_left_alone(tmp_path: Path) -> None:
    ws = _workspace(tmp_path, "hg+https://bitbucket.org/x/y#egg=a[b]\n")
    assert ReplaceVcsDep().plan(ws, ctx("dead-vcs-dependency")) is None


# ---------------------------------------------------------------------------
# preinstall-build-dep
# ---------------------------------------------------------------------------


def test_pyecharts_log_picks_jupyterpip_not_pip() -> None:
    log = (LOGS / "pyecharts-app.log").read_text(encoding="utf-8", errors="replace")
    assert "No module named 'pip'" in log  # decoy later in the log (and 'jupyterpip' first)
    patch = PreinstallBuildDep().plan(Path("."), ctx("undeclared-build-dependency", log))
    assert patch is not None
    assert patch.file_edits == ()
    assert patch.env.pip_preinstall == ("jupyter-pip", "setuptools", "wheel")
    assert patch.env.pip_flags == ("--no-build-isolation",)
    assert "jupyterpip" in patch.evidence


def test_pip_only_module_returns_none() -> None:
    log = "ModuleNotFoundError: No module named 'pip'\nModuleNotFoundError: No module named 'wheel'"
    assert PreinstallBuildDep().plan(Path("."), ctx("undeclared-build-dependency", log)) is None


def test_skips_ignored_modules_before_first_real_one() -> None:
    log = (
        "ModuleNotFoundError: No module named 'pkg_resources'\n"
        "ModuleNotFoundError: No module named 'setuptools'\n"
        "ModuleNotFoundError: No module named 'Cython.Build'\n"
        "ModuleNotFoundError: No module named 'numpy'\n"
    )
    patch = PreinstallBuildDep().plan(Path("."), ctx("undeclared-build-dependency", log))
    assert patch is not None
    assert patch.env.pip_preinstall == ("Cython", "setuptools", "wheel")


def test_distutils_removed_stdlib_uses_only_setuptools_and_wheel() -> None:
    log = (LOGS / "removed_stdlib_synthetic.log").read_text(encoding="utf-8", errors="replace")
    patch = PreinstallBuildDep().plan(Path("."), ctx("removed-stdlib", log))
    assert patch is not None
    assert patch.file_edits == ()
    assert patch.env.pip_preinstall == ("setuptools", "wheel")
    assert patch.env.pip_flags == ("--no-build-isolation",)
    assert "distutils" in patch.evidence


def test_alias_table() -> None:
    assert IMPORT_TO_PYPI == {
        "yaml": "PyYAML",
        "PIL": "Pillow",
        "cv2": "opencv-python-headless",
        "bs4": "beautifulsoup4",
        "sklearn": "scikit-learn",
        "jupyterpip": "jupyter-pip",
    }
    for module, pypi in IMPORT_TO_PYPI.items():
        log = f"ModuleNotFoundError: No module named '{module}'"
        patch = PreinstallBuildDep().plan(Path("."), ctx("undeclared-build-dependency", log))
        assert patch is not None
        assert patch.env.pip_preinstall[0] == pypi


def test_invalid_module_names_rejected() -> None:
    for bad in ("foo bar", "a;b", "-x", "x-", "$(id)", "a/b", "a==1 b", ".", "_"):
        log = f"ModuleNotFoundError: No module named '{bad}'"
        assert PreinstallBuildDep().plan(Path("."), ctx("undeclared-build-dependency", log)) is None, bad


def test_strict_pattern() -> None:
    for ok in ("setuptools", "PyYAML", "jupyter-pip", "foo>=1.0,<2", "a.b_c==1.0.*"):
        assert is_strict_requirement(ok), ok
    for bad in ("", " x", "x\n", "git+https://github.com/a/b", "x[extra]", "x; python_version<'3'", "x @ http://a"):
        assert not is_strict_requirement(bad), bad


@settings(max_examples=300, deadline=None)
@given(module=st.text(max_size=40), cause=st.sampled_from(["undeclared-build-dependency", "removed-stdlib"]))
def test_property_preinstall_entries_always_strict(module: str, cause: str) -> None:
    log = f"ModuleNotFoundError: No module named '{module}'"
    patch = PreinstallBuildDep().plan(Path("."), ctx(cause, log))
    if patch is None:
        return
    assert all(is_strict_requirement(p) for p in patch.env.pip_preinstall)
    assert patch.env.pip_flags == ("--no-build-isolation",)
    assert patch.file_edits == ()
