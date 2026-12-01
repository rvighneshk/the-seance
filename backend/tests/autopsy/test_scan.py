"""Tests for backend/app/autopsy/scan.py — tasks 4.1, 4.2 (print-statement counter).

Covers
------
- Each Python-2 counter (print_statement, except_comma, raise_comma,
  octal_literal, py2_imports).
- Directory exclusions (.git, build, dist, node_modules, venv, .venv).
- Framework detection (from requirements.txt and from .py source).
- Entry-point detection (root level and one directory down).
- Manifest detection and install-manifest precedence.
- runnable derived field.
- py2_total_hits property.
- Hypothesis: counts never decrease when matching lines are added;
  scanning the same folder twice returns identical results.
- No-execution proof: a file that writes a marker at import time is
  scanned without the marker ever being created.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.scan import ScanResult, scan_repo

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    """Create a minimal repo layout from a {relative_path: content} dict."""
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# 1. Per-counter unit tests
# ---------------------------------------------------------------------------


def test_print_statement_counted(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": 'print "hello"\nprint "world"\n'})
    result = scan_repo(tmp_path)
    assert result.print_statement == 2
    assert result.py_files == 1


def test_print_call_not_counted(tmp_path: Path) -> None:
    """Python-3 print() calls must not be counted as print statements."""
    make_repo(tmp_path, {"app.py": 'print("hello")\nprint("world")\n'})
    result = scan_repo(tmp_path)
    assert result.print_statement == 0


def test_print_bare_name_counted(tmp_path: Path) -> None:
    """``print foo`` is a Python-2 print statement and must be counted."""
    make_repo(tmp_path, {"app.py": "print foo\nprint bar\n"})
    result = scan_repo(tmp_path)
    assert result.print_statement == 2


def test_print_space_paren_not_counted(tmp_path: Path) -> None:
    """``print (foo)`` is a valid Python-3 expression and must not be counted."""
    make_repo(tmp_path, {"app.py": "print (foo)\nprint (1 + 2)\n"})
    result = scan_repo(tmp_path)
    assert result.print_statement == 0


def test_except_comma_counted(tmp_path: Path) -> None:
    code = (
        "try:\n"
        "    pass\n"
        "except ValueError, e:\n"
        "    pass\n"
        "except TypeError, exc:\n"
        "    pass\n"
    )
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.except_comma == 2


def test_except_comma_modern_not_counted(tmp_path: Path) -> None:
    code = "try:\n    pass\nexcept ValueError as e:\n    pass\n"
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.except_comma == 0


def test_raise_comma_counted(tmp_path: Path) -> None:
    code = 'raise ValueError, "bad input"\nraise RuntimeError, "oops"\n'
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.raise_comma == 2


def test_raise_modern_not_counted(tmp_path: Path) -> None:
    code = 'raise ValueError("bad")\nraise RuntimeError("oops")\n'
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.raise_comma == 0


def test_octal_literal_counted(tmp_path: Path) -> None:
    code = "mode = 0755\nmask = 0644\n"
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.octal_literal == 2


def test_octal_modern_not_counted(tmp_path: Path) -> None:
    """Python-3 octal (0o755) and hex (0xFF) must not be counted."""
    code = "mode = 0o755\nhex_val = 0xFF\n"
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.octal_literal == 0


@pytest.mark.parametrize(
    "code, expected",
    [
        ("os.chmod(p, 0755)\n",         1),
        ("ids = [007, 012]\n",           2),
        ("umask(022)\n",                 1),
    ],
)
def test_octal_literal_counted_cases(tmp_path: Path, code: str, expected: int) -> None:
    """Real Python-2 octal literals must be counted."""
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.octal_literal == expected


@pytest.mark.parametrize(
    "code",
    [
        "x = 0.05\n",
        "value = 0.007\n",
        "'2017-01-05'\n",
        "# 2017-03-07\n",
        "mode = 0o755\n",
        "hex_val = 0xFF\n",
        "x = 0\n",
    ],
)
def test_octal_false_positives_not_counted(tmp_path: Path, code: str) -> None:
    """Decimals, dates, comments, Python-3 literals, and plain zero must not be counted."""
    make_repo(tmp_path, {"app.py": code})
    result = scan_repo(tmp_path)
    assert result.octal_literal == 0


@pytest.mark.parametrize(
    "import_line",
    [
        "import urllib2",
        "import urlparse",
        "import ConfigParser",
        "import StringIO",
        "import cPickle",
        "import Queue",
        "import httplib",
        "from urllib2 import urlopen",
        "from ConfigParser import SafeConfigParser",
    ],
)
def test_py2_import_counted(tmp_path: Path, import_line: str) -> None:
    make_repo(tmp_path, {"app.py": f"{import_line}\npass\n"})
    result = scan_repo(tmp_path)
    assert result.py2_imports >= 1


def test_py2_import_modern_urllib_not_counted(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": "import urllib.request\nfrom urllib.parse import urlparse\n"})
    result = scan_repo(tmp_path)
    assert result.py2_imports == 0


def test_multiple_counters_accumulate_across_files(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "a.py": 'print "a"\n',
        "b.py": 'print "b"\n',
        "c.py": "import urllib2\n",
    })
    result = scan_repo(tmp_path)
    assert result.print_statement == 2
    assert result.py2_imports == 1
    assert result.py_files == 3


def test_py2_total_hits_sums_counters(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "app.py": (
            'print "hi"\n'
            "except ValueError, e:\n    pass\n"
            'raise RuntimeError, "x"\n'
            "import urllib2\n"
            "mode = 0755\n"
        )
    })
    result = scan_repo(tmp_path)
    assert result.py2_total_hits == (
        result.print_statement
        + result.except_comma
        + result.raise_comma
        + result.octal_literal
        + result.py2_imports
    )


# ---------------------------------------------------------------------------
# 2. Directory exclusion
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "excluded_dir",
    [".git", "build", "dist", "node_modules", "venv", ".venv"],
)
def test_excluded_dir_not_counted(tmp_path: Path, excluded_dir: str) -> None:
    """Code inside an excluded directory must not affect any counter."""
    make_repo(tmp_path, {
        f"{excluded_dir}/evil.py": 'print "should not count"\nimport urllib2\n',
        "real.py": "x = 1\n",
    })
    result = scan_repo(tmp_path)
    assert result.print_statement == 0
    assert result.py2_imports == 0
    assert result.py_files == 1  # only real.py


def test_excluded_dir_nested_not_counted(tmp_path: Path) -> None:
    """Subdirectories nested inside excluded dirs are also excluded."""
    make_repo(tmp_path, {
        "build/subdir/deep.py": 'print "deep"\n',
        "src/ok.py": "pass\n",
    })
    result = scan_repo(tmp_path)
    assert result.print_statement == 0
    assert result.py_files == 1


def test_non_excluded_subdirs_are_scanned(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "src/module.py": 'print "counted"\n',
        "tests/test_x.py": 'print "counted too"\n',
    })
    result = scan_repo(tmp_path)
    assert result.print_statement == 2
    assert result.py_files == 2


# ---------------------------------------------------------------------------
# 3. Framework detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "framework",
    ["flask", "django", "fastapi", "bottle", "tornado", "pyramid", "aiohttp", "streamlit"],
)
def test_framework_detected_from_requirements(tmp_path: Path, framework: str) -> None:
    make_repo(tmp_path, {"requirements.txt": f"{framework}==2.0\n"})
    result = scan_repo(tmp_path)
    assert framework in result.frameworks


@pytest.mark.parametrize(
    "framework, import_line",
    [
        ("flask", "from flask import Flask"),
        ("django", "import django"),
        ("fastapi", "from fastapi import FastAPI"),
        ("bottle", "import bottle"),
        ("tornado", "import tornado.web"),
        ("pyramid", "from pyramid.config import Configurator"),
        ("aiohttp", "from aiohttp import web"),
        ("streamlit", "import streamlit as st"),
    ],
)
def test_framework_detected_from_source(tmp_path: Path, framework: str, import_line: str) -> None:
    make_repo(tmp_path, {"app.py": f"{import_line}\n"})
    result = scan_repo(tmp_path)
    assert framework in result.frameworks


def test_framework_name_lowercased(tmp_path: Path) -> None:
    """Framework names in results are always lowercase."""
    make_repo(tmp_path, {"requirements.txt": "Flask==2.0\nDjango==4.0\n"})
    result = scan_repo(tmp_path)
    assert "flask" in result.frameworks
    assert "django" in result.frameworks
    assert all(f == f.lower() for f in result.frameworks)


def test_no_frameworks_returns_empty_list(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": "x = 1\n"})
    result = scan_repo(tmp_path)
    assert result.frameworks == []


def test_frameworks_list_is_sorted(tmp_path: Path) -> None:
    make_repo(tmp_path, {"requirements.txt": "tornado==6.0\nflask==2.0\ndjango==4.0\n"})
    result = scan_repo(tmp_path)
    assert result.frameworks == sorted(result.frameworks)


# ---------------------------------------------------------------------------
# 4. Entry-point detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "entrypoint",
    ["manage.py", "app.py", "wsgi.py", "main.py", "run.py", "server.py",
     "Procfile", "docker-compose.yml"],
)
def test_entrypoint_detected_at_root(tmp_path: Path, entrypoint: str) -> None:
    make_repo(tmp_path, {entrypoint: "# entrypoint\n"})
    result = scan_repo(tmp_path)
    assert entrypoint in result.entrypoints


@pytest.mark.parametrize(
    "entrypoint",
    ["manage.py", "app.py", "wsgi.py", "Procfile"],
)
def test_entrypoint_detected_one_level_down(tmp_path: Path, entrypoint: str) -> None:
    make_repo(tmp_path, {f"myproject/{entrypoint}": "# nested\n"})
    result = scan_repo(tmp_path)
    assert entrypoint in result.entrypoints


def test_entrypoint_not_detected_two_levels_down(tmp_path: Path) -> None:
    """Entry points two directories deep should not be detected."""
    make_repo(tmp_path, {"a/b/manage.py": "# too deep\n"})
    result = scan_repo(tmp_path)
    assert "manage.py" not in result.entrypoints


def test_no_entrypoints_returns_empty_list(tmp_path: Path) -> None:
    make_repo(tmp_path, {"lib.py": "pass\n"})
    result = scan_repo(tmp_path)
    assert result.entrypoints == []


# ---------------------------------------------------------------------------
# 5. Manifest detection and install-manifest precedence
# ---------------------------------------------------------------------------


def test_requirements_txt_detected(tmp_path: Path) -> None:
    make_repo(tmp_path, {"requirements.txt": "flask==2.0\n"})
    result = scan_repo(tmp_path)
    assert "requirements.txt" in result.manifests
    assert result.install_manifest == "requirements.txt"


def test_setup_py_detected(tmp_path: Path) -> None:
    make_repo(tmp_path, {"setup.py": "from setuptools import setup\nsetup()\n"})
    result = scan_repo(tmp_path)
    assert "setup.py" in result.manifests
    assert result.install_manifest == "setup.py"


def test_pyproject_toml_detected(tmp_path: Path) -> None:
    make_repo(tmp_path, {"pyproject.toml": "[project]\nname = 'x'\n"})
    result = scan_repo(tmp_path)
    assert "pyproject.toml" in result.manifests
    assert result.install_manifest == "pyproject.toml"


def test_pipfile_alone_gives_no_install_manifest(tmp_path: Path) -> None:
    make_repo(tmp_path, {"Pipfile": "[[source]]\nurl = 'https://pypi.org'\n"})
    result = scan_repo(tmp_path)
    assert "Pipfile" in result.manifests
    assert result.install_manifest is None


def test_requirements_txt_beats_pyproject_toml(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "requirements.txt": "flask==2.0\n",
        "pyproject.toml": "[project]\nname = 'x'\n",
    })
    result = scan_repo(tmp_path)
    assert result.install_manifest == "requirements.txt"


def test_requirements_txt_beats_setup_py(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "requirements.txt": "flask==2.0\n",
        "setup.py": "from setuptools import setup\nsetup()\n",
    })
    result = scan_repo(tmp_path)
    assert result.install_manifest == "requirements.txt"


def test_pyproject_toml_beats_setup_py(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "pyproject.toml": "[project]\nname = 'x'\n",
        "setup.py": "from setuptools import setup\nsetup()\n",
    })
    result = scan_repo(tmp_path)
    assert result.install_manifest == "pyproject.toml"


def test_all_manifests_appear_in_list(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "requirements.txt": "flask\n",
        "setup.py": "setup()\n",
        "pyproject.toml": "[project]\n",
        "Pipfile": "[[source]]\n",
    })
    result = scan_repo(tmp_path)
    assert set(result.manifests) == {"requirements.txt", "setup.py", "pyproject.toml", "Pipfile"}
    assert result.install_manifest == "requirements.txt"


def test_no_manifests(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": "pass\n"})
    result = scan_repo(tmp_path)
    assert result.manifests == []
    assert result.install_manifest is None


# ---------------------------------------------------------------------------
# 6. runnable derived field
# ---------------------------------------------------------------------------


def test_runnable_true_when_framework_and_entrypoint(tmp_path: Path) -> None:
    make_repo(tmp_path, {
        "requirements.txt": "flask==2.0\n",
        "app.py": "from flask import Flask\n",
    })
    result = scan_repo(tmp_path)
    assert result.runnable is True


def test_runnable_false_when_no_framework(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": "x = 1\n"})
    result = scan_repo(tmp_path)
    assert result.runnable is False


def test_runnable_false_when_no_entrypoint(tmp_path: Path) -> None:
    make_repo(tmp_path, {"requirements.txt": "flask==2.0\n", "lib.py": "from flask import Flask\n"})
    result = scan_repo(tmp_path)
    assert result.runnable is False


# ---------------------------------------------------------------------------
# 7. ScanResult is frozen
# ---------------------------------------------------------------------------


def test_scan_result_is_frozen(tmp_path: Path) -> None:
    make_repo(tmp_path, {"app.py": "pass\n"})
    result = scan_repo(tmp_path)
    with pytest.raises(ValidationError):
        result.py_files = 999  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 8. No-execution proof
# ---------------------------------------------------------------------------


def test_scan_never_executes_repo_code(tmp_path: Path) -> None:
    """Scanning a file that writes a marker at import time must not create it.

    If scan_repo were to import or exec the file, the marker would appear.
    """
    marker = tmp_path / "EXECUTED"
    # This file would create `marker` if ever imported or exec'd.
    evil_code = (
        "import pathlib\n"
        f"pathlib.Path({str(marker)!r}).write_text('executed', encoding='utf-8')\n"
        'print "this is also python2"\n'
    )
    make_repo(tmp_path, {"evil.py": evil_code})

    result = scan_repo(tmp_path)

    assert not marker.exists(), "scan_repo executed repo code (marker file was created)"
    # The scan should still have read the file and counted the print statement.
    assert result.print_statement == 1
    assert result.py_files == 1


# ---------------------------------------------------------------------------
# 9. Hypothesis: counts never decrease when matching lines are added
# ---------------------------------------------------------------------------

# Strategies for generating matching lines for each counter.
_MATCHING_LINES: dict[str, list[str]] = {
    "print_statement": ['print "hello"\n', "print 'world'\n"],
    "except_comma":    ["except ValueError, e:\n    pass\n"],
    "raise_comma":     ['raise ValueError, "msg"\n'],
    "octal_literal":   ["mode = 0755\n"],
    "py2_imports":     ["import urllib2\n", "import Queue\n", "import httplib\n"],
}


@given(
    counter=st.sampled_from(list(_MATCHING_LINES.keys())),
    n_extra=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=100, deadline=None)
def test_count_never_decreases_when_lines_added(
    counter: str, n_extra: int
) -> None:
    """Adding more matching lines for a counter must not decrease its count."""
    import tempfile, shutil
    tmp = Path(tempfile.mkdtemp())
    try:
        base_content = "x = 1\n"
        extra_lines = (_MATCHING_LINES[counter] * n_extra)[:n_extra]
        extra_content = "".join(extra_lines)

        base_path = tmp / "base.py"
        base_path.write_text(base_content, encoding="utf-8")
        base_count = getattr(scan_repo(tmp), counter)

        base_path.write_text(base_content + extra_content, encoding="utf-8")
        new_count = getattr(scan_repo(tmp), counter)

        assert new_count >= base_count, (
            f"{counter}: count decreased from {base_count} to {new_count} "
            f"after adding {n_extra} matching line(s)"
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# 10. Hypothesis: scanning the same folder twice gives identical results
# ---------------------------------------------------------------------------


@given(
    py2_lines=st.lists(
        st.sampled_from([
            'print "hi"\n',
            "except ValueError, e:\n    pass\n",
            'raise RuntimeError, "x"\n',
            "import urllib2\n",
            "mode = 0755\n",
        ]),
        min_size=0,
        max_size=10,
    ),
    framework=st.sampled_from(["", "flask==2.0\n", "django==4.0\n"]),
)
@settings(max_examples=100, deadline=None)
def test_scan_is_deterministic(
    py2_lines: list[str], framework: str
) -> None:
    """Scanning the same repo twice must return equal results."""
    import tempfile, shutil
    tmp = Path(tempfile.mkdtemp())
    try:
        make_repo(tmp, {
            "app.py": "".join(py2_lines),
            "requirements.txt": framework,
        })
        assert scan_repo(tmp) == scan_repo(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
