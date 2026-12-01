"""Property-based tests for URL validation in backend/app/autopsy/clone.py.

Covers R1.1 (accept valid HTTPS GitHub URLs) and the rejection of:
  - other hosts
  - http:// URLs
  - extra path segments
  - shell metacharacters and injection strings
  - whitespace
  - .git suffix
  - query strings and fragments

Covers R1.1 (normalize_github_url):
  - trailing .git is stripped before validation
  - trailing / is stripped before validation
  - normalization is idempotent on valid URLs
  - injection characters are still rejected after normalization

Uses Hypothesis for systematic exploration.
"""
from __future__ import annotations

import string

import pytest
from hypothesis import given, settings, example
from hypothesis import strategies as st

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.clone import CloneError, normalize_github_url, validate_github_url

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Valid GitHub identifier characters (owner names are more restricted than repo
# names; both are covered by the same regex).
_GITHUB_NAME_CHARS = string.ascii_letters + string.digits + "-"
_REPO_NAME_CHARS = string.ascii_letters + string.digits + "-_."


def _valid_name(chars: str, min_size: int = 1) -> st.SearchStrategy[str]:
    """Strategy: a string that could be a GitHub owner or repo name."""
    return (
        st.text(alphabet=chars, min_size=min_size, max_size=40)
        .filter(lambda s: not s.startswith("-"))
        .filter(lambda s: not s.endswith("-"))
        .filter(lambda s: "--" not in s)
        .filter(lambda s: len(s) >= 1)
    )


def _valid_repo_name() -> st.SearchStrategy[str]:
    """Strategy: a valid repo name that is never '.', '..', or ending in '.git'."""
    return (
        _valid_name(_REPO_NAME_CHARS)
        .filter(lambda s: s not in (".", ".."))
        .filter(lambda s: not s.endswith(".git"))
    )


def _valid_url() -> st.SearchStrategy[str]:
    return st.builds(
        lambda owner, repo: f"https://github.com/{owner}/{repo}",
        owner=_valid_name(_GITHUB_NAME_CHARS),
        repo=_valid_repo_name(),
    )


# ---------------------------------------------------------------------------
# Property: every well-formed HTTPS GitHub URL is accepted
# ---------------------------------------------------------------------------


@given(_valid_url())
@settings(max_examples=500)
def test_valid_urls_accepted(url: str) -> None:
    """validate_github_url must return the URL unchanged for every valid input."""
    result = validate_github_url(url)
    assert result == url


# ---------------------------------------------------------------------------
# Property: .git-suffix URLs are always rejected
# ---------------------------------------------------------------------------


@example("https://github.com/0/.git")  # Hypothesis-found regression case
@given(
    st.builds(
        lambda owner, repo: f"https://github.com/{owner}/{repo}.git",
        owner=_valid_name(_GITHUB_NAME_CHARS),
        repo=_valid_name(_REPO_NAME_CHARS),
    )
)
def test_git_suffix_rejected(url: str) -> None:
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Property: other hosts are always rejected
# ---------------------------------------------------------------------------


_OTHER_HOSTS = st.sampled_from(
    [
        "https://gitlab.com",
        "https://bitbucket.org",
        "https://codeberg.org",
        "https://sr.ht",
        "https://example.com",
        "https://notgithub.com",
        "https://github.com.evil.example.com",
    ]
)


@given(
    host=_OTHER_HOSTS,
    owner=_valid_name(_GITHUB_NAME_CHARS),
    repo=_valid_name(_REPO_NAME_CHARS),
)
def test_other_hosts_rejected(host: str, owner: str, repo: str) -> None:
    url = f"{host}/{owner}/{repo}"
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Property: http:// (non-TLS) is always rejected
# ---------------------------------------------------------------------------


@given(
    owner=_valid_name(_GITHUB_NAME_CHARS),
    repo=_valid_name(_REPO_NAME_CHARS),
)
def test_http_rejected(owner: str, repo: str) -> None:
    url = f"http://github.com/{owner}/{repo}"
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Property: extra path segments are rejected
# ---------------------------------------------------------------------------


@given(
    owner=_valid_name(_GITHUB_NAME_CHARS),
    repo=_valid_name(_REPO_NAME_CHARS),
    extra=st.text(
        alphabet=string.ascii_letters + string.digits + "-_",
        min_size=1,
        max_size=20,
    ),
)
def test_extra_path_segments_rejected(owner: str, repo: str, extra: str) -> None:
    url = f"https://github.com/{owner}/{repo}/{extra}"
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Property: shell metacharacters are always rejected
# ---------------------------------------------------------------------------

_SHELL_META_CHARS = list(r' ;|&`$<>\'\"\\{}()[]!#^~' + "\t\n\r")


@given(
    owner=_valid_name(_GITHUB_NAME_CHARS),
    repo=_valid_name(_REPO_NAME_CHARS),
    meta=st.sampled_from(_SHELL_META_CHARS),
    position=st.integers(min_value=0, max_value=10),
)
def test_shell_metacharacters_rejected(
    owner: str, repo: str, meta: str, position: int
) -> None:
    base = f"https://github.com/{owner}/{repo}"
    # Insert the metacharacter at the given position in the base URL
    pos = position % (len(base) + 1)
    url = base[:pos] + meta + base[pos:]
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Parametrised: specific known-bad inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        # .git suffix
        "https://github.com/owner/repo.git",
        # dot-only repo names (rejected even after normalization strips .git)
        "https://github.com/0/.git",
        "https://github.com/a/.",
        "https://github.com/a/..",
        # double-.git suffix (normalization strips one; the other stays and fails)
        "https://github.com/a/b.git.git",
        # trailing slash
        "https://github.com/owner/repo/",
        # query string
        "https://github.com/owner/repo?tab=readme",
        # fragment
        "https://github.com/owner/repo#readme",
        # leading hyphen in owner
        "https://github.com/-owner/repo",
        # trailing hyphen in owner
        "https://github.com/owner-/repo",
        # double hyphen in owner
        "https://github.com/ow--ner/repo",
        # bare http
        "http://github.com/owner/repo",
        # SSH URL
        "git@github.com:owner/repo.git",
        # git:// protocol
        "git://github.com/owner/repo",
        # command injection attempts
        "https://github.com/owner/repo; rm -rf /",
        "https://github.com/owner/repo`id`",
        "https://github.com/owner/repo$(whoami)",
        # other host that starts with github.com
        "https://github.com.attacker.com/owner/repo",
        # empty owner
        "https://github.com//repo",
        # empty repo
        "https://github.com/owner/",
        # totally different scheme
        "file:///etc/passwd",
        "ftp://github.com/owner/repo",
        # whitespace
        "https://github.com/owner /repo",
        "https://github.com/owner/re po",
        # just a bare name
        "owner/repo",
    ],
)
def test_known_bad_urls_rejected(bad_url: str) -> None:
    with pytest.raises(CloneError) as exc_info:
        validate_github_url(bad_url)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Parametrised: specific known-good inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "good_url",
    [
        "https://github.com/django/django",
        "https://github.com/pallets/flask",
        "https://github.com/tiangolo/fastapi",
        "https://github.com/user123/my-repo",
        "https://github.com/A/B",
        "https://github.com/org-name/repo_name",
        "https://github.com/user/repo.py",
        "https://github.com/user/my.repo-name",
    ],
)
def test_known_good_urls_accepted(good_url: str) -> None:
    assert validate_github_url(good_url) == good_url


# ---------------------------------------------------------------------------
# normalize_github_url — parametrised round-trip cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected_canonical",
    [
        # trailing .git is stripped
        ("https://github.com/owner/repo.git", "https://github.com/owner/repo"),
        # trailing slash is stripped
        ("https://github.com/owner/repo/", "https://github.com/owner/repo"),
        # leading and trailing whitespace is stripped
        ("  https://github.com/owner/repo  ", "https://github.com/owner/repo"),
        # already canonical — returned unchanged
        ("https://github.com/owner/repo", "https://github.com/owner/repo"),
    ],
)
def test_normalize_returns_canonical(raw: str, expected_canonical: str) -> None:
    assert normalize_github_url(raw) == expected_canonical


# ---------------------------------------------------------------------------
# normalize_github_url — inputs still rejected after normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "still_bad",
    [
        # dot-only repo: stripping .git leaves "." which is invalid
        "https://github.com/0/.git",
        # dot-only repo names passed without .git suffix
        "https://github.com/a/.",
        "https://github.com/a/..",
        # double .git: stripping one leaves b.git, which still ends in .git
        "https://github.com/a/b.git.git",
    ],
)
def test_normalize_still_rejects(still_bad: str) -> None:
    with pytest.raises(CloneError) as exc_info:
        normalize_github_url(still_bad)
    assert exc_info.value.kind == "invalid-url"


# ---------------------------------------------------------------------------
# Property: normalize(valid_url + ".git") == valid_url
# ---------------------------------------------------------------------------


@given(_valid_url())
@settings(max_examples=400)
def test_normalize_strips_git_suffix(url: str) -> None:
    assert normalize_github_url(url + ".git") == url


# ---------------------------------------------------------------------------
# Property: normalize(valid_url + "/") == valid_url
# ---------------------------------------------------------------------------


@given(_valid_url())
@settings(max_examples=400)
def test_normalize_strips_trailing_slash(url: str) -> None:
    assert normalize_github_url(url + "/") == url


# ---------------------------------------------------------------------------
# Property: normalization is idempotent on valid URLs
# ---------------------------------------------------------------------------


@given(_valid_url())
@settings(max_examples=400)
def test_normalize_idempotent(url: str) -> None:
    once = normalize_github_url(url)
    twice = normalize_github_url(once)
    assert once == twice


# ---------------------------------------------------------------------------
# Property: injection characters are still rejected after normalization
# ---------------------------------------------------------------------------


@given(
    owner=_valid_name(_GITHUB_NAME_CHARS),
    repo=_valid_name(_REPO_NAME_CHARS),
    meta=st.sampled_from(_SHELL_META_CHARS),
    position=st.integers(min_value=0, max_value=10),
)
def test_normalize_still_rejects_injection(
    owner: str, repo: str, meta: str, position: int
) -> None:
    # Insert the metacharacter somewhere inside the URL body (after the scheme)
    # so that it cannot be stripped by leading/trailing whitespace removal.
    # Whitespace at position 0 or at the end is intentionally handled by
    # normalize_github_url, so we anchor injection inside "github.com/...".
    body = f"github.com/{owner}/{repo}"
    pos = position % (len(body) + 1)
    url = "https://" + body[:pos] + meta + body[pos:]
    with pytest.raises(CloneError) as exc_info:
        normalize_github_url(url)
    assert exc_info.value.kind == "invalid-url"
