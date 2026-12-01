"""Hypothesis property-based tests for backend/app/autopsy/scrub.py.

Properties
----------
1. Idempotence: scrub(scrub(x)) == scrub(x) for all text.
2. No generated host path survives scrubbing (Windows, POSIX home, POSIX tmp).
3. No env-variable value (for a sensitive key name) survives scrubbing.
4. No token survives scrubbing (GitHub ghp_, github_pat_, AWS AKIA, Google AIza,
   Bearer, NAME=value pairs).
5. Text that contains none of the above is returned unchanged.
"""
from __future__ import annotations

import re
import string
import sys
from pathlib import Path

from hypothesis import given, settings, assume
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.scrub import scrub

# ---------------------------------------------------------------------------
# Shared alphabet / building blocks
# ---------------------------------------------------------------------------

# Printable ASCII minus characters that cause false-positive pattern matches
# (backslash would create Win paths, colon would create drive letters, etc.)
_SAFE_ALPHABET = string.ascii_letters + string.digits + " .,!?()[]{}+-=_@#%^&*"

_safe_text = st.text(alphabet=_SAFE_ALPHABET, min_size=0, max_size=200)

_username = st.text(
    alphabet=string.ascii_lowercase + string.digits,
    min_size=1,
    max_size=20,
)

_path_segment = st.text(
    alphabet=string.ascii_letters + string.digits + "_-",
    min_size=1,
    max_size=20,
)

_drive_letter = st.sampled_from(list(string.ascii_uppercase))

# ---------------------------------------------------------------------------
# Property 1: Idempotence
# ---------------------------------------------------------------------------


@given(text=_safe_text)
@settings(max_examples=500)
def test_idempotent_safe_text(text: str) -> None:
    """scrub(scrub(x)) == scrub(x) for safe text (no patterns expected)."""
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    drive=_drive_letter,
    user=_username,
    segments=st.lists(_path_segment, min_size=0, max_size=4),
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_idempotent_windows_paths(
    drive: str, user: str, segments: list[str], suffix: str
) -> None:
    """scrub is idempotent on text containing Windows paths."""
    path = drive + ":\\" + "\\".join(["Users", user] + segments)
    text = f"log line with {path} in it {suffix}"
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    user=_username,
    segments=st.lists(_path_segment, min_size=0, max_size=4),
    prefix=st.sampled_from(["/home/", "/Users/"]),
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_idempotent_posix_home_paths(
    user: str, segments: list[str], prefix: str, suffix: str
) -> None:
    """scrub is idempotent on text containing POSIX home paths."""
    path = prefix + user + ("/" + "/".join(segments) if segments else "")
    text = f"error at {path} end {suffix}"
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    segments=st.lists(_path_segment, min_size=1, max_size=4),
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_idempotent_posix_tmp_paths(segments: list[str], suffix: str) -> None:
    """scrub is idempotent on text containing /tmp/... paths."""
    path = "/tmp/" + "/".join(segments)
    text = f"workspace at {path} {suffix}"
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    secret=st.text(alphabet=string.ascii_letters + string.digits, min_size=4, max_size=40),
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_idempotent_env_values(secret: str, suffix: str) -> None:
    """scrub is idempotent when given an env mapping with sensitive values."""
    env = {"API_KEY": secret}
    text = f"using secret {secret} done {suffix}"
    once = scrub(text, env=env)
    twice = scrub(once, env=env)
    assert once == twice


@given(
    tail=st.text(
        alphabet=string.ascii_letters + string.digits + "_",
        min_size=36,
        max_size=36,
    ),
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_idempotent_github_classic_token(tail: str, suffix: str) -> None:
    """scrub is idempotent on text containing a GitHub classic token."""
    token = "ghp_" + tail
    text = f"auth {token} end {suffix}"
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


# ---------------------------------------------------------------------------
# Property 2: No host path survives
# ---------------------------------------------------------------------------


@given(
    drive=_drive_letter,
    user=_username,
    segments=st.lists(_path_segment, min_size=1, max_size=4),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_no_windows_path_survives(
    drive: str, user: str, segments: list[str], prefix: str, suffix: str
) -> None:
    """No Windows host path should appear in the scrubbed output."""
    path = drive + ":\\" + "\\".join(["Users", user] + segments)
    text = prefix + " " + path + " " + suffix
    result = scrub(text)
    # The original path's user-specific portion must not survive.
    assert user not in result or "<home>" in result or "<workspace>" in result
    # More directly: the full path string must not appear verbatim.
    assert path not in result


@given(
    user=_username,
    segments=st.lists(_path_segment, min_size=1, max_size=4),
    home_prefix=st.sampled_from(["/home/", "/Users/"]),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_no_posix_home_path_survives(
    user: str, segments: list[str], home_prefix: str, prefix: str, suffix: str
) -> None:
    """No POSIX home path should appear in the scrubbed output."""
    path = home_prefix + user + "/" + "/".join(segments)
    text = prefix + " " + path + " " + suffix
    result = scrub(text)
    assert path not in result
    assert "<home>" in result


@given(
    segments=st.lists(_path_segment, min_size=1, max_size=4),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_posix_tmp_path_survives(
    segments: list[str], prefix: str, suffix: str
) -> None:
    """No /tmp/ path should appear in the scrubbed output."""
    path = "/tmp/" + "/".join(segments)
    text = prefix + " " + path + " " + suffix
    result = scrub(text)
    assert path not in result
    assert "<workspace>" in result


# ---------------------------------------------------------------------------
# Property 3: No sensitive env value survives
# ---------------------------------------------------------------------------

_SENSITIVE_KEY_NAMES = [
    "API_KEY",
    "SECRET_KEY",
    "ACCESS_TOKEN",
    "GITHUB_TOKEN",
    "DB_PASSWORD",
    "APP_SECRET",
    "CLIENT_SECRET",
    "PASSWORD",
    "MY_KEY",
]


@given(
    key_name=st.sampled_from(_SENSITIVE_KEY_NAMES),
    value=st.text(
        alphabet=string.ascii_letters + string.digits + "!@#%",
        min_size=4,
        max_size=40,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_no_env_value_survives(
    key_name: str, value: str, prefix: str, suffix: str
) -> None:
    """Env values for sensitive key names must not appear in scrubbed output."""
    # Avoid accidental overlap with token patterns (ghp_, AIza, etc.)
    assume(not value.startswith(("ghp_", "github_pat_", "AKIA", "AIza", "Bearer")))
    # Avoid the value looking like a scrubbing placeholder already
    assume("<redacted>" not in value)
    assume("<workspace>" not in value)
    assume("<home>" not in value)
    assume("<github-token>" not in value)
    assume("<aws-key>" not in value)
    assume("<google-key>" not in value)

    env = {key_name: value}
    text = prefix + " secret=" + value + " " + suffix
    result = scrub(text, env=env)
    assert value not in result


# ---------------------------------------------------------------------------
# Property 4: No token survives
# ---------------------------------------------------------------------------


@given(
    tail=st.text(
        alphabet=string.ascii_letters + string.digits + "_",
        min_size=36,
        max_size=36,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_github_classic_token_survives(
    tail: str, prefix: str, suffix: str
) -> None:
    """GitHub classic PATs (ghp_<36>) must be replaced."""
    token = "ghp_" + tail
    text = prefix + " " + token + " " + suffix
    result = scrub(text)
    assert token not in result
    assert "<github-token>" in result


@given(
    tail=st.text(
        alphabet=string.ascii_letters + string.digits + "_",
        min_size=59,
        max_size=80,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_github_fine_grained_pat_survives(
    tail: str, prefix: str, suffix: str
) -> None:
    """GitHub fine-grained PATs (github_pat_<59+>) must be replaced."""
    token = "github_pat_" + tail
    text = prefix + " " + token + " " + suffix
    result = scrub(text)
    assert token not in result
    assert "<github-token>" in result


@given(
    tail=st.text(
        alphabet=string.ascii_uppercase + string.digits,
        min_size=16,
        max_size=16,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_aws_key_survives(tail: str, prefix: str, suffix: str) -> None:
    """AWS access key IDs (AKIA<16>) must be replaced."""
    key = "AKIA" + tail
    text = prefix + " " + key + " " + suffix
    result = scrub(text)
    assert key not in result
    assert "<aws-key>" in result


@given(
    tail=st.text(
        alphabet=string.ascii_letters + string.digits + "_-",
        min_size=35,
        max_size=35,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_google_key_survives(tail: str, prefix: str, suffix: str) -> None:
    """Google API keys (AIza<35>) must be replaced."""
    key = "AIza" + tail
    text = prefix + " " + key + " " + suffix
    result = scrub(text)
    assert key not in result
    assert "<google-key>" in result


@given(
    tail=st.text(
        # Real alphabet for the Google key tail: letters, digits, underscore, hyphen.
        alphabet=string.ascii_letters + string.digits + "_-",
        min_size=35,
        max_size=35,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_google_key_with_dash_and_underscore_never_survives(
    tail: str, prefix: str, suffix: str
) -> None:
    """Google keys whose tail contains - and _ (the real alphabet) must not survive.

    This is a targeted property that generates only from the real character class,
    ensuring the pattern covers the full alphabet regardless of which characters
    Hypothesis happens to place at each position.
    """
    key = "AIza" + tail
    text = prefix + " " + key + " " + suffix
    result = scrub(text)
    assert key not in result


@given(
    tail=st.text(
        alphabet=string.ascii_letters + string.digits + "_-",
        min_size=35,
        max_size=35,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_google_key_with_real_alphabet_idempotent(
    tail: str, prefix: str, suffix: str
) -> None:
    """scrub is idempotent on Google keys from the real [A-Za-z0-9_-] alphabet."""
    key = "AIza" + tail
    text = prefix + " " + key + " " + suffix
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    # Real GitHub fine-grained PAT tail: [A-Za-z0-9_]{59,}
    # We generate a tail that always contains at least one underscore to exercise
    # the mid-underscore structure (22 chars + _ + 59 chars in real tokens).
    part1=st.text(
        alphabet=string.ascii_letters + string.digits,
        min_size=1,
        max_size=30,
    ),
    part2=st.text(
        alphabet=string.ascii_letters + string.digits,
        min_size=58,   # part1 (1+) + _ (1) + part2 (58+) >= 60 chars total >= 59 ✓
        max_size=80,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_github_pat_with_mid_underscore_never_survives(
    part1: str, part2: str, prefix: str, suffix: str
) -> None:
    """Fine-grained PATs containing a mid-underscore separator must not survive.

    The token is built as github_pat_<part1>_<part2> so the tail always
    contains at least one underscore, mirroring the real GitHub PAT structure.
    Total tail length is at least 1+1+58 = 60 >= 59, so the pattern matches.
    """
    token = "github_pat_" + part1 + "_" + part2
    text = prefix + " " + token + " " + suffix
    result = scrub(text)
    assert token not in result


@given(
    part1=st.text(
        alphabet=string.ascii_letters + string.digits,
        min_size=1,
        max_size=30,
    ),
    part2=st.text(
        alphabet=string.ascii_letters + string.digits,
        min_size=58,
        max_size=80,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=400)
def test_github_pat_with_mid_underscore_idempotent(
    part1: str, part2: str, prefix: str, suffix: str
) -> None:
    """scrub is idempotent on fine-grained PATs with the real mid-underscore structure."""
    token = "github_pat_" + part1 + "_" + part2
    text = prefix + " " + token + " " + suffix
    once = scrub(text)
    twice = scrub(once)
    assert once == twice


@given(
    token=st.text(
        alphabet=string.ascii_letters + string.digits + "_-.",
        min_size=20,
        max_size=100,
    ),
    prefix=_safe_text,
    suffix=_safe_text,
)
@settings(max_examples=300)
def test_no_bearer_token_survives(token: str, prefix: str, suffix: str) -> None:
    """Bearer tokens (20–100 non-whitespace chars) must be replaced."""
    # Avoid generating a token that starts with a path character causing interference
    assume(not token.startswith(("/", "\\")))
    text = prefix + " Bearer " + token + " " + suffix
    result = scrub(text)
    assert "Bearer " + token not in result
    assert "Bearer <redacted>" in result


# ---------------------------------------------------------------------------
# Property 5: Innocent text is unchanged
# ---------------------------------------------------------------------------

# Text that cannot contain any pattern:
# - no Windows drive letters followed by :\
# - no /home/, /Users/, /tmp/
# - no ghp_, github_pat_, AKIA, AIza
# - no Bearer
# - no NAME=value with sensitive name
_TRULY_INNOCENT_ALPHABET = (
    string.ascii_lowercase
    + string.digits
    + " .,?!-+()[]"
)


@given(
    text=st.text(alphabet=_TRULY_INNOCENT_ALPHABET, min_size=0, max_size=300)
)
@settings(max_examples=500)
def test_innocent_text_unchanged(text: str) -> None:
    """Text without any secret pattern must be returned verbatim."""
    result = scrub(text)
    assert result == text
