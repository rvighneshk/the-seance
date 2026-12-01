"""Tests for backend/app/fixers/pins.py (Fixers task 3 and 3.1)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.fixers.pins import (
    find_lines,
    find_setup_requirements,
    normalize_name,
    parse_requirements,
    remove_requirement,
    remove_specifier,
    render_requirements,
    set_setup_specifier,
    set_specifier,
    vcs_repo_name,
)

REPOS = Path(__file__).parent.parent / "fixtures" / "repos"


def _fixture(tomb: str, name: str) -> str:
    return (REPOS / tomb / name).read_bytes().decode("utf-8")


def _edit(text: str, fn, *args) -> str:  # type: ignore[no-untyped-def]
    return render_requirements(fn(parse_requirements(text), *args))


# ---------------------------------------------------------------------------
# normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,want",
    [("Django", "django"), ("zope.interface", "zope-interface"), ("Flask_Bootstrap", "flask-bootstrap"),
     ("a--b__c..d", "a-b-c-d"), ("PIL", "pil")],
)
def test_normalize_name(raw: str, want: str) -> None:
    assert normalize_name(raw) == want


# ---------------------------------------------------------------------------
# parsing (synthetic)
# ---------------------------------------------------------------------------


def test_parse_all_line_kinds_and_numbers() -> None:
    text = (
        "# header\n"
        "\n"
        "-r base.txt\n"
        "--index-url https://example.org/simple\n"
        "-c constraints.txt\n"
        "Foo_Bar[extra1, extra2] >= 1.0, < 2 ; python_version < '3'  # why\n"
        "baz\n"
    )
    lines = parse_requirements(text)
    assert [ln.kind for ln in lines] == [
        "comment", "blank", "include", "option", "include", "requirement", "requirement"
    ]
    assert [ln.line_number for ln in lines] == [1, 2, 3, 4, 5, 6, 7]
    foo = lines[5]
    assert foo.name == "Foo_Bar" and foo.normalized_name == "foo-bar"
    assert foo.extras == ("extra1", "extra2")
    assert foo.specifiers == ">=1.0,<2"
    assert foo.markers == "python_version < '3'  # why".split("  #")[0]
    assert foo.vcs_url is None
    assert foo.raw_line == "Foo_Bar[extra1, extra2] >= 1.0, < 2 ; python_version < '3'  # why"
    assert lines[6].specifiers == "" and lines[6].markers is None


def test_parse_vcs_and_url_forms() -> None:
    lines = parse_requirements(
        "hg+https://bitbucket.org/ubernostrum/django-registration#egg=django-registration\n"
        "git://github.com/a/b.git\n"
        "-e git+https://github.com/a/c.git#egg=c\n"
        "pkg @ https://example.org/pkg.zip\n"
    )
    assert lines[0].vcs_url.startswith("hg+https://") and lines[0].name == "django-registration"
    assert lines[1].vcs_url == "git://github.com/a/b.git" and lines[1].name is None
    assert lines[2].editable and lines[2].name == "c" and lines[2].kind == "requirement"
    assert lines[3].name == "pkg" and lines[3].vcs_url == "https://example.org/pkg.zip"


def test_vcs_repo_name() -> None:
    assert vcs_repo_name("hg+https://bitbucket.org/u/proj#egg=named") == "named"
    assert vcs_repo_name("git+https://github.com/u/proj.git") == "proj"
    assert vcs_repo_name("git://github.com/u/proj/") == "proj"


def test_hash_continuation_lines_are_not_requirements() -> None:
    text = "foo==1.0 \\\n    --hash=sha256:abc \\\n    --hash=sha256:def\nbar==2\n"
    lines = parse_requirements(text)
    assert [ln.kind for ln in lines] == ["requirement", "continuation", "continuation", "requirement"]
    assert lines[0].specifiers == "==1.0"
    assert render_requirements(lines) == text
    out = _edit(text, remove_specifier, "foo")
    assert out == "foo \\\n    --hash=sha256:abc \\\n    --hash=sha256:def\nbar==2\n"


def test_crlf_and_missing_final_newline_preserved() -> None:
    text = "a==1\r\n# c\r\nb==2"
    assert render_requirements(parse_requirements(text)) == text
    assert _edit(text, remove_specifier, "b") == "a==1\r\n# c\r\nb"


def test_unparsable_line_is_kept_verbatim() -> None:
    text = "this is not a requirement\n"
    lines = parse_requirements(text)
    assert lines[0].kind == "other" and render_requirements(lines) == text


# ---------------------------------------------------------------------------
# edits (synthetic)
# ---------------------------------------------------------------------------


def test_remove_specifier_keeps_marker_comment_and_extras() -> None:
    text = "foo[x]==1.0 ; python_version<'3'  # keep\nother==1\n"
    assert _edit(text, remove_specifier, "foo") == "foo[x] ; python_version<'3'  # keep\nother==1\n"


def test_remove_specifier_with_spaces_and_comment() -> None:
    assert _edit("foo >= 1.0 # c\n", remove_specifier, "foo") == "foo # c\n"


def test_remove_specifier_unpinned_is_unchanged() -> None:
    assert _edit("foo\n", remove_specifier, "foo") == "foo\n"


def test_set_specifier_replaces_and_inserts() -> None:
    assert _edit("foo==1.0  # c\n", set_specifier, "FOO", ">=2") == "foo>=2  # c\n".replace("foo", "foo", 1)
    assert _edit("foo # c\nbar==1\n", set_specifier, "foo", "<3") == "foo<3 # c\nbar==1\n"
    assert _edit("foo ; m\n", set_specifier, "foo", "<3") == "foo<3 ; m\n"


def test_set_specifier_matches_normalized_names_only() -> None:
    text = "Zope.Interface==4.1.3\nzope==1\n"
    assert _edit(text, remove_specifier, "zope_interface") == "Zope.Interface\nzope==1\n"


@pytest.mark.parametrize("bad", ["", "  ", ">=1\n", ">=1 # x", ">=1; x", "'>=1'"])
def test_set_specifier_rejects_unsafe_specifier(bad: str) -> None:
    with pytest.raises(ValueError):
        set_specifier(parse_requirements("foo==1\n"), "foo", bad)


def test_url_requirement_specifier_untouched() -> None:
    text = "git+https://github.com/a/b.git#egg=b\n"
    assert _edit(text, remove_specifier, "b") == text


def test_remove_requirement_and_renumber() -> None:
    lines = remove_requirement(parse_requirements("a==1\nb==2\n# c\n"), "B")
    assert render_requirements(lines) == "a==1\n# c\n"
    assert [ln.line_number for ln in lines] == [1, 2]


def test_remove_requirement_drops_hash_continuations() -> None:
    text = "a==1 \\\n  --hash=x\nb==2\n"
    assert _edit(text, remove_requirement, "a") == "b==2\n"


def test_find_lines() -> None:
    lines = parse_requirements("Foo==1\n# foo\nfoo[x]\n")
    assert [ln.line_number for ln in find_lines(lines, "FOO")] == [1, 3]


# ---------------------------------------------------------------------------
# real fixture files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tomb", ["channels-example", "open-data-catalog", "pyecharts-app"]
)
def test_real_requirements_round_trip(tomb: str) -> None:
    text = _fixture(tomb, "requirements.txt")
    assert render_requirements(parse_requirements(text)) == text


def test_open_data_catalog_vcs_line() -> None:
    lines = parse_requirements(_fixture("open-data-catalog", "requirements.txt"))
    vcs = [ln for ln in lines if ln.vcs_url]
    assert len(vcs) == 1
    assert vcs[0].vcs_url.startswith("hg+https://bitbucket.org/ubernostrum/django-registration")
    assert vcs[0].name == "django-registration"
    assert vcs_repo_name(vcs[0].vcs_url) == "django-registration"


def test_open_data_catalog_remove_backport_and_unpin() -> None:
    text = _fixture("open-data-catalog", "requirements.txt")
    out = _edit(text, remove_requirement, "wsgiref")
    assert "wsgiref" not in out and out.count("\n") == text.count("\n") - 1
    assert find_lines(parse_requirements(text), "wsgiref")[0].specifiers == "==0.1.2"
    out2 = _edit(text, remove_specifier, "psycopg2")
    before, after = text.splitlines(), out2.splitlines()
    changed = [(b, a) for b, a in zip(before, after) if b != a]
    assert changed == [("psycopg2==2.5", "psycopg2")] and len(before) == len(after)


def test_channels_example_psycopg2_and_name_matching() -> None:
    text = _fixture("channels-example", "requirements.txt")
    lines = parse_requirements(text)
    assert find_lines(lines, "psycopg2")[0].specifiers == "==2.6.1"
    assert find_lines(lines, "django")[0].name == "Django"
    assert find_lines(lines, "zope_interface")[0].name == "zope.interface"
    out = _edit(text, remove_specifier, "psycopg2")
    assert out.replace("psycopg2\r\n", "psycopg2==2.6.1\r\n") == text


def test_pyecharts_app_no_trailing_newline_survives() -> None:
    text = _fixture("pyecharts-app", "requirements.txt")
    out = _edit(text, remove_specifier, "Flask-Bootstrap")
    assert out == text.replace("Flask-Bootstrap==3.3.7.1", "Flask-Bootstrap")
    assert find_lines(parse_requirements(text), "flask_bootstrap")[0].specifiers == "==3.3.7.1"


# ---------------------------------------------------------------------------
# setup.py
# ---------------------------------------------------------------------------


def test_userena_install_requires_literals() -> None:
    src = _fixture("django-userena", "setup.py")
    lits = find_setup_requirements(src)
    assert [lit.value for lit in lits] == [
        "easy_thumbnails",
        "django-guardian<=1.4.1",
        "html2text==2014.12.29",
        "ordereddict",
    ]
    guardian = lits[1]
    assert src[guardian.start : guardian.end] == "'django-guardian<=1.4.1'"
    assert guardian.name == "django-guardian"
    assert guardian.requirement.specifiers == "<=1.4.1"
    assert guardian.line_number == src[: guardian.start].count("\n") + 1


def test_userena_remove_upper_bound_touches_only_that_literal() -> None:
    src = _fixture("django-userena", "setup.py")
    out = set_setup_specifier(src, "django_guardian", None)
    assert out == src.replace("'django-guardian<=1.4.1'", "'django-guardian'")


def test_set_setup_specifier_replaces_value() -> None:
    src = _fixture("django-userena", "setup.py")
    out = set_setup_specifier(src, "html2text", ">=2014")
    assert out == src.replace("'html2text==2014.12.29'", "'html2text>=2014'")


def test_set_setup_specifier_unknown_package_is_identity() -> None:
    src = _fixture("django-userena", "setup.py")
    assert set_setup_specifier(src, "nonexistent", None) == src


def test_gargoyle_install_vs_tests_require() -> None:
    src = _fixture("gargoyle", "setup.py")
    assert [lit.value for lit in find_setup_requirements(src)] == [
        "django-modeldict>=1.2.0",
        "nexus>=0.2.3",
        "django-jsonfield>=0.9.2,<0.9.13",
    ]
    tests = find_setup_requirements(src, ("tests_require",))
    assert [lit.value for lit in tests] == ["Django>=1.4,<1.8", "django-nose", "nose", "South"]
    out = set_setup_specifier(src, "django-jsonfield", ">=0.9.2")
    assert out == src.replace("'django-jsonfield>=0.9.2,<0.9.13'", "'django-jsonfield>=0.9.2'")


def test_setup_scanner_handles_python2_syntax_and_forms() -> None:
    src = (
        "print 'not python 3'\n"
        "install_requires = [\n"
        "    'a>=1',  # 'commented'\n"
        "    u\"b==2\", \"\"\"c<3\"\"\",\n"
        "    ('nested',),\n"
        "]\n"
        "install_requires.append('d')\n"
        "install_requires.extend(['e', 'f==1'])\n"
        "setup(install_requires=['g'], other=['not-a-req'])\n"
        "if install_requires == ['x']: pass\n"
    )
    assert [lit.value for lit in find_setup_requirements(src)] == [
        "a>=1", "b==2", "c<3", "nested", "d", "e", "f==1", "g"
    ]
    out = set_setup_specifier(src, "b", None)
    assert out == src.replace('u"b==2"', 'u"b"')


def test_setup_scanner_does_not_execute_code(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    src = f"open({str(marker)!r}, 'w').write('x')\ninstall_requires = ['a']\n"
    assert [lit.value for lit in find_setup_requirements(src)] == ["a"]
    assert not marker.exists()


def test_setup_unterminated_string_does_not_hang() -> None:
    assert find_setup_requirements("install_requires = ['a', 'b") == [
        lit for lit in find_setup_requirements("install_requires = ['a', 'b") if lit.value == "a"
    ]


# ---------------------------------------------------------------------------
# Hypothesis properties
# ---------------------------------------------------------------------------

_PKG = st.from_regex(r"[A-Za-z][A-Za-z0-9]{0,5}([-_.][A-Za-z0-9]{1,4}){0,2}", fullmatch=True)
_VERSION = st.from_regex(r"[0-9]{1,2}(\.[0-9]{1,2}){0,2}", fullmatch=True)
_SPEC = st.lists(
    st.tuples(st.sampled_from(["==", ">=", "<=", "<", ">", "!=", "~="]), _VERSION), min_size=0, max_size=2
).map(lambda xs: ",".join(op + v for op, v in xs))
_WS = st.sampled_from(["", " ", "  "])
_COMMENT_TEXT = st.text(alphabet="abc xyz#-=", max_size=12)


@st.composite
def _requirement_line(draw):  # type: ignore[no-untyped-def]
    name = draw(_PKG)
    extras = draw(st.sampled_from(["", "[x]", "[a, b]"]))
    spec = draw(_SPEC)
    marker = draw(st.sampled_from(["", " ; python_version < '3'", "; sys_platform=='win32'"]))
    comment = draw(st.sampled_from(["", "  # note", " #x"]))
    return draw(_WS) + name + extras + draw(_WS) + spec + draw(_WS) + marker + comment


_OTHER_LINE = st.one_of(
    st.just(""),
    st.just("   "),
    _COMMENT_TEXT.map(lambda t: "#" + t),
    st.sampled_from(["-r base.txt", "-c c.txt", "--index-url https://x/y", "-e git+https://github.com/a/b.git#egg=b",
                     "git://github.com/a/b.git", "hg+https://bitbucket.org/u/p#egg=p", "foo @ https://x/y.zip",
                     "foo==1 \\", "   --hash=sha256:ab"]),
)
_EOL = st.sampled_from(["\n", "\r\n", "\r"])


@st.composite
def _requirements_file(draw):  # type: ignore[no-untyped-def]
    lines = draw(st.lists(st.one_of(_requirement_line(), _OTHER_LINE), max_size=12))
    eols = [draw(_EOL) for _ in lines]
    final_newline = draw(st.booleans())
    out = "".join(line + eol for line, eol in zip(lines, eols))
    if lines and not final_newline:
        out = out[: len(out) - len(eols[-1])]
    return out


@given(_requirements_file())
@settings(max_examples=300, deadline=None)
def test_property_parse_render_round_trip(text: str) -> None:
    assert render_requirements(parse_requirements(text)) == text


@given(st.text(max_size=200))
@settings(max_examples=300, deadline=None)
def test_property_round_trip_for_arbitrary_text(text: str) -> None:
    lines = parse_requirements(text)
    assert render_requirements(lines) == text
    assert [ln.line_number for ln in lines] == list(range(1, len(lines) + 1))


@given(_requirements_file(), st.data())
@settings(max_examples=300, deadline=None)
def test_property_removing_a_pin_never_changes_other_lines(text: str, data) -> None:  # type: ignore[no-untyped-def]
    lines = parse_requirements(text)
    names = [ln.name for ln in lines if ln.kind == "requirement" and ln.name]
    target = data.draw(st.sampled_from(names)) if names else "nonexistent"
    want = normalize_name(target)

    out = remove_specifier(lines, target)
    assert len(out) == len(lines)
    for before, after in zip(lines, out):
        is_target = before.kind == "requirement" and before.normalized_name == want
        if not is_target:
            assert after is before and after.text == before.text
        else:
            assert after.kind == before.kind and after.name == before.name
            assert after.extras == before.extras and after.markers == before.markers
            assert after.vcs_url == before.vcs_url and after.eol == before.eol
            if before.vcs_url is None:
                assert after.specifiers == ""
    # the other lines are byte-identical in the rendered output too
    other_before = [ln.text for ln in lines if not (ln.kind == "requirement" and ln.normalized_name == want)]
    other_after = [ln.text for ln in out if not (ln.kind == "requirement" and ln.normalized_name == want)]
    assert other_before == other_after
    # and removing again changes nothing
    assert render_requirements(remove_specifier(out, target)) == render_requirements(out)


@given(_requirements_file(), st.data(), _SPEC.filter(bool))
@settings(max_examples=200, deadline=None)
def test_property_set_specifier_only_touches_target(text: str, data, spec: str) -> None:  # type: ignore[no-untyped-def]
    lines = parse_requirements(text)
    names = [ln.name for ln in lines if ln.kind == "requirement" and ln.name and not ln.vcs_url]
    if not names:
        return
    target = data.draw(st.sampled_from(names))
    want = normalize_name(target)
    out = set_specifier(lines, target, spec)
    for before, after in zip(lines, out):
        if not (before.kind == "requirement" and before.normalized_name == want):
            assert after is before
        elif before.vcs_url is None:
            assert after.specifiers == spec.replace(" ", "")


@given(_requirements_file(), st.data())
@settings(max_examples=200, deadline=None)
def test_property_remove_requirement_only_removes_target(text: str, data) -> None:  # type: ignore[no-untyped-def]
    lines = parse_requirements(text)
    names = [ln.name for ln in lines if ln.kind == "requirement" and ln.name]
    if not names:
        return
    want = normalize_name(data.draw(st.sampled_from(names)))
    out = remove_requirement(lines, want)
    kept = [ln for ln in lines if not (ln.kind == "requirement" and ln.normalized_name == want)]
    # continuation lines that belonged to a removed requirement may also go
    out_texts = [ln.text for ln in out]
    kept_texts = [ln.text for ln in kept]
    it = iter(kept_texts)
    assert all(t in it for t in out_texts)  # out is an ordered subsequence of kept
    assert not find_lines(out, want)


@given(st.text(max_size=40))
@settings(max_examples=300, deadline=None)
def test_property_normalize_name_is_idempotent(name: str) -> None:
    once = normalize_name(name)
    assert normalize_name(once) == once


@given(_PKG, _PKG)
@settings(max_examples=100, deadline=None)
def test_property_normalization_ignores_separators_and_case(a: str, b: str) -> None:
    assert normalize_name(a.upper().replace("-", "_")) == normalize_name(a.lower().replace("_", "."))
