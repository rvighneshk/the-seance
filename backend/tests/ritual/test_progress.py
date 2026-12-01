"""Tests for backend/app/ritual/progress.py (Ritual task 4 and 4.1)."""
from __future__ import annotations

import hashlib
import random
import re
import sys
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.ritual.progress import fingerprint, normalize

LOGS = Path(__file__).parent.parent / "fixtures" / "logs"


def log_lines(name: str) -> list[str]:
    return (LOGS / name).read_text(encoding="utf-8", errors="replace").splitlines()


def find_line(name: str, needle: str) -> str:
    for line in log_lines(name):
        if needle in line:
            return line.strip()
    raise AssertionError(f"{needle!r} not found in {name}")


# ---------------------------------------------------------------------------
# normalize
# ---------------------------------------------------------------------------


def test_lowercase_digits_hex_whitespace() -> None:
    assert normalize("  Error   at  LINE 301\t in\nfoo ") == "error at line <n> in foo"
    assert normalize("commit deadbeef01 and cafebabe") == "commit <h> and <h>"
    assert normalize("sha 0123456789abcdef0123456789abcdef01234567") == "sha <h>"
    assert normalize("short beef12 stays") == "short beef<n> stays"
    assert normalize("python3.12 and 2.10.5") == "python<n>.<n> and <n>.<n>.<n>"


def test_hex_needs_whole_token_and_8_chars() -> None:
    assert normalize("abcdefgh") == "abcdefgh"  # 'g' and 'h' are not hex
    assert normalize("abcdefab") == "<h>"
    assert normalize("abcdefa") == "abcdefa"
    assert normalize("xabcdefab") == "xabcdefab"  # inside a longer word


def test_posix_and_windows_temp_paths() -> None:
    assert normalize('File "/tmp/pip-build-env-yqh4a0dj/overlay/x.py", line 3') == 'file "<tmp> line <n>'  # \S+ takes the closing quote and comma too
    assert normalize("cloning to /var/tmp/abc/def now") == "cloning to <tmp> now"
    assert normalize("at /private/tmp/x1/y") == "at <tmp>"
    assert normalize(r"C:\Users\Me\AppData\Local\Temp\pip-install-ab12\pkg\setup.py failed") == "<tmp> failed"
    assert normalize("D:/work/Temp/build_9/a.py") == "<tmp>"
    assert normalize(r"c:\windows\temp\x") == "<tmp>"


def test_non_temp_paths_are_kept() -> None:
    assert normalize("/work/setup.py") == "/work/setup.py"
    assert normalize("/work/tmp/x.py") == "/work/tmp/x.py"
    assert normalize("/usr/lib/python3/site-packages/foo") == "/usr/lib/python<n>/site-packages/foo"
    assert normalize(r"C:\Users\Me\project\setup.py") == r"c:\users\me\project\setup.py"


def test_package_and_module_names_stay_visible() -> None:
    assert "jupyterpip" in normalize("ModuleNotFoundError: No module named 'jupyterpip'")
    assert "django-registration" in normalize("Cloning hg https://bitbucket.org/ubernostrum/django-registration")
    assert "psycopg2" not in normalize("psycopg2==2.6.1")  # digits are masked...
    assert normalize("psycopg2==2.6.1").startswith("psycopg")  # ...the name itself stays


# ---------------------------------------------------------------------------
# fingerprint
# ---------------------------------------------------------------------------


def test_fingerprint_is_sha256_of_cause_pipe_normalized_line() -> None:
    expected = hashlib.sha256(b"unknown|error <n>").hexdigest()
    assert fingerprint("unknown", "ERROR 42") == expected
    assert fingerprint("unknown", None) == hashlib.sha256(b"unknown|").hexdigest()
    assert len(fingerprint("x", "y")) == 64


def test_cause_matters() -> None:
    assert fingerprint("a", "same line") != fingerprint("b", "same line")


def test_different_missing_module_gives_different_fingerprint() -> None:
    real = find_line("pyecharts-app.log", "No module named 'jupyterpip'")
    other = real.replace("jupyterpip", "foo")
    assert "foo" in other
    cause = "undeclared-build-dependency"
    assert fingerprint(cause, real) != fingerprint(cause, other)
    assert fingerprint(cause, real) == fingerprint(cause, real)


def test_jupyterpip_vs_pip_differ() -> None:
    a = find_line("pyecharts-app.log", "No module named 'jupyterpip'")
    b = find_line("pyecharts-app.log", "No module named 'pip'")
    assert fingerprint("undeclared-build-dependency", a) != fingerprint("undeclared-build-dependency", b)


def test_same_real_line_with_other_temp_dir_and_hashes_matches() -> None:
    line = find_line("Open-Data-Catalog.log", "Running command hg clone")
    assert "/tmp/pip-install-fs1_twqs/django-registration_d3ffe17686ae474f8202847b6571bd6c" in line
    varied = line.replace("pip-install-fs1_twqs", "pip-install-zz9yyxxw").replace(
        "d3ffe17686ae474f8202847b6571bd6c", "00112233445566778899aabbccddeeff"
    )
    assert varied != line
    assert fingerprint("dead-vcs-dependency", line) == fingerprint("dead-vcs-dependency", varied)

    traceback = find_line("channels-example.log", "SetuptoolsDeprecationWarning: License classifiers")
    other_run = traceback.replace("is6drfjm", "abcd1234")
    assert other_run != traceback
    assert fingerprint("native-build-failure", traceback) == fingerprint("native-build-failure", other_run)


def test_real_log_cache_lines_share_one_fingerprint() -> None:
    lines = [ln.strip() for ln in log_lines("gargoyle.log") if "Stored in directory: /tmp/" in ln]
    assert len(lines) >= 2
    assert len({fingerprint("python2-syntax", ln) for ln in lines}) == 1


def test_every_real_log_line_normalizes_idempotently() -> None:
    for path in LOGS.glob("*.log"):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            once = normalize(line)
            assert normalize(once) == once


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


@settings(max_examples=500, deadline=None)
@given(st.text(max_size=200))
def test_property_normalize_is_idempotent(text: str) -> None:
    once = normalize(text)
    assert normalize(once) == once


_ascii_line = st.text(
    alphabet=st.sampled_from(list("abcdefghijklmnopqrstuvwxyzABCDEF0123456789 _-./:'\"=<>\\\t")), max_size=120
)


@settings(max_examples=500, deadline=None)
@given(text=_ascii_line, seed=st.integers(0, 2**32))
def test_property_changing_digits_never_changes_fingerprint(text: str, seed: int) -> None:
    rng = random.Random(seed)
    changed = "".join(rng.choice("0123456789") if c.isdigit() else c for c in text)
    assert fingerprint("c", text) == fingerprint("c", changed)


_hex = st.text(alphabet="0123456789abcdef", min_size=8, max_size=64)
_word = st.text(alphabet="ghijklmnopqrstuvwxyz", min_size=3, max_size=12)


@settings(max_examples=300, deadline=None)
@given(a=_hex, b=_hex, tmp_a=_word, tmp_b=_word, prefix=_word)
def test_property_changing_hex_strings_or_temp_dir_names_never_changes_fingerprint(
    a: str, b: str, tmp_a: str, tmp_b: str, prefix: str
) -> None:
    template = "ERROR in {p} build {h} at /tmp/pip-{t}/src, line 7"
    first = template.format(p=prefix, h=a, t=tmp_a)
    second = template.format(p=prefix, h=b, t=tmp_b)
    assert fingerprint("c", first) == fingerprint("c", second)
    windows = r"failed C:\Users\x\AppData\Local\Temp\pip-{t}\a.py ({h})"
    assert fingerprint("c", windows.format(t=tmp_a, h=a)) == fingerprint("c", windows.format(t=tmp_b, h=b))


@settings(max_examples=300, deadline=None)
@given(name=st.text(alphabet="ghijklmnopqrstuvwxyz_", min_size=1, max_size=15), data=st.data())
def test_property_changing_a_letter_in_a_module_name_changes_fingerprint(name: str, data: st.DataObject) -> None:
    index = data.draw(st.integers(0, len(name) - 1))
    replacement = data.draw(st.sampled_from([c for c in "ghijklmnopqrstuvwxyz_" if c != name[index]]))
    other = name[:index] + replacement + name[index + 1 :]
    assert other != name

    def line(module: str) -> str:
        return f"ModuleNotFoundError: No module named '{module}'"

    assert fingerprint("undeclared-build-dependency", line(name)) != fingerprint(
        "undeclared-build-dependency", line(other)
    )
    assert re.search(re.escape(name), normalize(line(name)))
