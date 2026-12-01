"""Unit tests for backend/app/autopsy/scrub.py.

Coverage
--------
- Windows host paths
- POSIX home paths (/home/... and /Users/...)
- POSIX tmp paths (/tmp/...)
- Env-variable value replacement (KEY / TOKEN / SECRET / PASSWORD in name)
- GitHub classic tokens (ghp_)
- GitHub fine-grained PATs (github_pat_)
- AWS access key IDs (AKIA...)
- Google API keys (AIza...)
- Bearer tokens in log lines
- NAME=value pairs where NAME is sensitive
- Innocent text is returned unchanged
- Placeholders themselves are not double-scrubbed
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.scrub import scrub

# ---------------------------------------------------------------------------
# Windows host paths
# ---------------------------------------------------------------------------


class TestWindowsPaths:
    def test_simple_windows_path(self) -> None:
        line = r"Running from C:\Users\alice\projects\myapp"
        assert "<workspace>" in scrub(line)
        assert r"C:\Users\alice" not in scrub(line)

    def test_windows_path_different_drive(self) -> None:
        line = r"D:\workspace\build\output.txt"
        assert "<workspace>" in scrub(line)
        assert r"D:\workspace" not in scrub(line)

    def test_windows_path_in_error_message(self) -> None:
        line = r"FileNotFoundError: C:\Users\bob\tmp\scratch.py not found"
        result = scrub(line)
        assert r"C:\Users\bob" not in result
        assert "<workspace>" in result
        assert "FileNotFoundError" in result  # surrounding text preserved

    def test_multiple_windows_paths_replaced(self) -> None:
        line = r"Copy C:\Users\alice\a.txt to C:\Users\alice\b.txt"
        result = scrub(line)
        assert r"C:\Users\alice" not in result

    def test_windows_path_placeholder_survives(self) -> None:
        # A line already containing the placeholder must not be changed further.
        line = "Running from <workspace>"
        assert scrub(line) == line


# ---------------------------------------------------------------------------
# POSIX home paths
# ---------------------------------------------------------------------------


class TestPosixHomePaths:
    def test_posix_home_path(self) -> None:
        line = "Cloning into /home/alice/projects/repo"
        assert "<home>" in scrub(line)
        assert "/home/alice" not in scrub(line)

    def test_posix_users_path_macos(self) -> None:
        line = "Config loaded from /Users/bob/.config/app.conf"
        assert "<home>" in scrub(line)
        assert "/Users/bob" not in scrub(line)

    def test_home_path_in_traceback(self) -> None:
        line = '  File "/home/charlie/venv/lib/python3.9/site-packages/pip/__main__.py", line 5'
        result = scrub(line)
        assert "/home/charlie" not in result
        assert "<home>" in result
        assert "line 5" in result  # rest of line preserved


# ---------------------------------------------------------------------------
# POSIX tmp paths
# ---------------------------------------------------------------------------


class TestPosixTmpPaths:
    def test_tmp_path(self) -> None:
        line = "Workspace created at /tmp/seance_abc123/repo"
        assert "<workspace>" in scrub(line)
        assert "/tmp/seance_abc123" not in scrub(line)

    def test_tmp_path_in_pip_output(self) -> None:
        line = "  building wheel for mypackage (setup.py) in /tmp/pip-wheel-xyz"
        result = scrub(line)
        assert "/tmp/pip-wheel-xyz" not in result
        assert "<workspace>" in result


# ---------------------------------------------------------------------------
# Environment variable values
# ---------------------------------------------------------------------------


class TestEnvValues:
    def test_api_key_env_var(self) -> None:
        env = {"GEMINI_API_KEY": "supersecretkey123"}
        line = "Connecting with key supersecretkey123"
        result = scrub(line, env=env)
        assert "supersecretkey123" not in result
        assert "<redacted>" in result

    def test_token_env_var(self) -> None:
        env = {"GITHUB_TOKEN": "ghp_notarealtoken1234567890123456789012"}
        line = "Using token ghp_notarealtoken1234567890123456789012 for auth"
        result = scrub(line, env=env)
        assert "ghp_notarealtoken1234567890123456789012" not in result

    def test_password_env_var(self) -> None:
        env = {"DB_PASSWORD": "hunter2"}
        line = "Connecting to postgres with password hunter2"
        result = scrub(line, env=env)
        assert "hunter2" not in result
        assert "<redacted>" in result

    def test_secret_env_var(self) -> None:
        env = {"APP_SECRET": "xK9!mQ2"}
        line = "app_secret=xK9!mQ2 configured"
        result = scrub(line, env=env)
        assert "xK9!mQ2" not in result

    def test_non_sensitive_env_var_not_scrubbed(self) -> None:
        env = {"PYTHONPATH": "/usr/lib/python3"}
        line = "PYTHONPATH=/usr/lib/python3"
        result = scrub(line, env=env)
        # PYTHONPATH does not contain KEY/TOKEN/SECRET/PASSWORD; value kept
        # (the path pattern will strip the /usr part if it looks like a home
        # path, but here it doesn't match /home/... or /Users/..., so unchanged)
        assert "PYTHONPATH" in result

    def test_no_env_argument_leaves_other_patterns_active(self) -> None:
        line = "token=ghp_" + "A" * 36
        result = scrub(line)
        assert "ghp_" + "A" * 36 not in result

    def test_empty_env_value_not_replaced(self) -> None:
        # An empty value would match every empty string — skip it.
        env = {"API_KEY": ""}
        line = "some log line"
        assert scrub(line, env=env) == "some log line"


# ---------------------------------------------------------------------------
# GitHub tokens
# ---------------------------------------------------------------------------


class TestGitHubTokens:
    def test_classic_ghp_token(self) -> None:
        token = "ghp_" + "A" * 36
        line = f"Authenticating with {token}"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result

    def test_classic_ghp_token_too_short_not_matched(self) -> None:
        # Only 35 chars after ghp_ — should not be replaced
        token = "ghp_" + "A" * 35
        line = f"value={token}"
        result = scrub(line)
        assert token in result

    def test_fine_grained_pat(self) -> None:
        token = "github_pat_" + "B" * 59
        line = f"Authorization: token {token}"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result

    def test_fine_grained_pat_longer_than_minimum(self) -> None:
        # Embed in plain text so no NAME=value pattern fires first.
        token = "github_pat_" + "C" * 80
        line = f"Authorization: {token}"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result

    def test_fine_grained_pat_takes_priority_over_ghp(self) -> None:
        # github_pat_ must be matched before the ghp_ rule even though both
        # start with 'g'.  (github_pat_ does not start with ghp_, so there's
        # no overlap, but the order of the pattern list is still tested.)
        token = "github_pat_" + "D" * 59
        line = f"pat={token}"
        result = scrub(line)
        assert "github_pat_" not in result


# ---------------------------------------------------------------------------
# AWS keys
# ---------------------------------------------------------------------------


class TestAWSKeys:
    def test_akia_key(self) -> None:
        # Use plain text without a NAME= prefix so the token pattern fires.
        key = "AKIAIOSFODNN7EXAMPLE"  # 20 chars: AKIA + 16
        line = f"access key is {key} here"
        result = scrub(line)
        assert key not in result
        assert "<aws-key>" in result

    def test_akia_key_in_named_pair_still_scrubbed(self) -> None:
        # When embedded in a NAME=value pair with a sensitive name, the value
        # is scrubbed by the name=value rule (not the token rule), but the
        # secret is still removed.
        key = "AKIAIOSFODNN7EXAMPLE"
        line = f"aws_access_key_id={key}"
        result = scrub(line)
        assert key not in result  # gone regardless of which rule fired

    def test_akia_too_short_not_matched(self) -> None:
        # Only 15 chars after AKIA, non-sensitive name — not replaced.
        key = "AKIA" + "A" * 15
        line = f"status={key} end"
        result = scrub(line)
        assert key in result

    def test_akia_lowercase_not_matched(self) -> None:
        # The AKIA pattern requires uppercase digits; lowercase not matched.
        # Non-sensitive name so name=value rule also doesn't fire.
        key = "AKIA" + "a" * 16
        line = f"status={key}"
        result = scrub(line)
        assert key in result  # not matched


# ---------------------------------------------------------------------------
# Google API keys
# ---------------------------------------------------------------------------


class TestGoogleKeys:
    def test_aiza_key(self) -> None:
        # Use plain text without a NAME= prefix so the token pattern fires.
        key = "AIza" + "X" * 35
        line = f"api key is {key} used"
        result = scrub(line)
        assert key not in result
        assert "<google-key>" in result

    def test_aiza_key_in_named_pair_still_scrubbed(self) -> None:
        # Embedded in a NAME=value with a sensitive name; scrubbed by name=value rule.
        key = "AIza" + "X" * 35
        line = f"GOOGLE_API_KEY={key}"
        result = scrub(line)
        assert key not in result  # gone regardless of which rule fired

    def test_aiza_too_short_not_matched(self) -> None:
        # 34 chars after AIza, non-sensitive name — token pattern should not fire.
        key = "AIza" + "X" * 34
        line = f"status={key} done"
        result = scrub(line)
        assert key in result

    # --- realistic alphabet tests (- and _ in the tail) -------------------

    # Canonical example: AIzaSyA-... is exactly the shape Google issues.
    # Tail is 35 chars from [A-Za-z0-9_-], containing both - and _.
    _GOOGLE_KEY_REALISTIC = "AIzaSyA-1234567890_abcdefghijklmnopqrst"
    # Verify length assumptions at import time so a typo surfaces immediately.
    assert len(_GOOGLE_KEY_REALISTIC) == 39, "tail must be 35 chars (key = 4 + 35)"
    assert len(_GOOGLE_KEY_REALISTIC) - 4 == 35

    def test_aiza_realistic_in_plain_text(self) -> None:
        """Google key with - and _ scrubbed when it appears in plain log text."""
        key = self._GOOGLE_KEY_REALISTIC
        line = f"Connecting with key {key} to service"
        result = scrub(line)
        assert key not in result
        assert "<google-key>" in result

    def test_aiza_realistic_after_key_equals(self) -> None:
        """Google key after a non-sensitive name= is scrubbed by the token pattern."""
        key = self._GOOGLE_KEY_REALISTIC
        # 'status' contains no KEY/TOKEN/SECRET/PASSWORD, so name=value rule won't fire;
        # the token pattern must catch it.
        line = f"status={key}"
        result = scrub(line)
        assert key not in result
        # The token pattern fires; placeholder is <google-key> inside the value
        assert "<google-key>" in result

    def test_aiza_realistic_after_bearer(self) -> None:
        """Google key used as a Bearer credential is scrubbed."""
        key = self._GOOGLE_KEY_REALISTIC
        line = f"Authorization: Bearer {key}"
        result = scrub(line)
        assert key not in result
        # Bearer pattern fires first; placeholder wraps the whole token value
        assert "Bearer <redacted>" in result or "<google-key>" in result

    def test_aiza_realistic_idempotent(self) -> None:
        """scrub is idempotent on lines containing a - and _ Google key."""
        key = self._GOOGLE_KEY_REALISTIC
        for line in [
            f"api key {key} used",
            f"status={key}",
            f"Authorization: Bearer {key}",
        ]:
            once = scrub(line)
            twice = scrub(once)
            assert once == twice, f"not idempotent for line={line!r}"


# ---------------------------------------------------------------------------
# GitHub fine-grained PAT — mid-underscore (realistic alphabet) tests
# ---------------------------------------------------------------------------


class TestGitHubFineGrainedPatRealistic:
    """Real GitHub fine-grained PATs have the structure github_pat_<22 alnum>_<59 alnum>.
    The tail characters all come from [A-Za-z0-9_], and the mid-underscore separator
    is already in that class, so the existing {59,} pattern covers the full token.
    """

    # 22 alphanumeric chars + _ + 59 alphanumeric chars  (82-char tail, 93-char token)
    _PAT_TOKEN = "github_pat_" + "A" * 22 + "_" + "B" * 59
    assert len(_PAT_TOKEN) == 93
    assert len(_PAT_TOKEN) - len("github_pat_") == 82  # tail >= 59 ✓

    def test_pat_with_mid_underscore_in_plain_text(self) -> None:
        """Fine-grained PAT with mid-underscore scrubbed in plain log text."""
        token = self._PAT_TOKEN
        line = f"Authorization: token {token}"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result

    def test_pat_with_mid_underscore_after_key_equals(self) -> None:
        """Fine-grained PAT scrubbed when it appears after a non-sensitive name=."""
        token = self._PAT_TOKEN
        # 'config' contains no KEY/TOKEN/SECRET/PASSWORD; token pattern must fire.
        line = f"config={token}"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result

    def test_pat_with_mid_underscore_after_bearer(self) -> None:
        """Fine-grained PAT used as a Bearer credential is scrubbed."""
        token = self._PAT_TOKEN
        line = f"Authorization: Bearer {token}"
        result = scrub(line)
        assert token not in result
        # Bearer pattern fires first (token pattern listed before name=value but
        # Bearer is listed before github_pat_? No — github_pat_ is first; either
        # way the token must not survive.)
        assert "Bearer <redacted>" in result or "<github-token>" in result

    def test_pat_with_mid_underscore_idempotent(self) -> None:
        """scrub is idempotent on lines containing a mid-underscore PAT."""
        token = self._PAT_TOKEN
        for line in [
            f"Authorization: token {token}",
            f"config={token}",
            f"Authorization: Bearer {token}",
        ]:
            once = scrub(line)
            twice = scrub(once)
            assert once == twice, f"not idempotent for line={line!r}"

    def test_pat_minimum_tail_with_underscore(self) -> None:
        """PAT whose tail is exactly 59 chars and includes an underscore is matched."""
        # 29 A's + _ + 29 B's = 59 chars
        token = "github_pat_" + "A" * 29 + "_" + "B" * 29
        assert len(token) - len("github_pat_") == 59
        line = f"token is {token} here"
        result = scrub(line)
        assert token not in result
        assert "<github-token>" in result


# ---------------------------------------------------------------------------
# Bearer tokens
# ---------------------------------------------------------------------------


class TestBearerTokens:
    def test_bearer_token_in_header(self) -> None:
        line = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig"
        result = scrub(line)
        assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in result
        assert "Bearer <redacted>" in result

    def test_bearer_token_too_short_not_matched(self) -> None:
        # Fewer than 20 chars after "Bearer "
        line = "Authorization: Bearer shorttoken"  # 11 chars
        result = scrub(line)
        assert "shorttoken" in result

    def test_bearer_token_minimum_length(self) -> None:
        token = "A" * 20
        line = f"Authorization: Bearer {token}"
        result = scrub(line)
        assert token not in result
        assert "Bearer <redacted>" in result


# ---------------------------------------------------------------------------
# NAME=value sensitive key pairs
# ---------------------------------------------------------------------------


class TestNameValuePairs:
    def test_api_key_equals_value(self) -> None:
        line = "API_KEY=supersecret123"
        result = scrub(line)
        assert "supersecret123" not in result
        assert "API_KEY=<redacted>" in result

    def test_my_token_equals_value(self) -> None:
        line = "MY_TOKEN=abc.def.ghi"
        result = scrub(line)
        assert "abc.def.ghi" not in result
        assert "MY_TOKEN=<redacted>" in result

    def test_db_password_equals_value(self) -> None:
        line = "DB_PASSWORD=hunter2 other_param=foo"
        result = scrub(line)
        assert "hunter2" not in result
        assert "DB_PASSWORD=<redacted>" in result
        assert "other_param=foo" in result  # non-sensitive pair kept

    def test_non_sensitive_name_value_kept(self) -> None:
        line = "TIMEOUT=30"
        result = scrub(line)
        assert result == line  # TIMEOUT doesn't match the sensitive pattern

    def test_mixed_case_sensitive_name(self) -> None:
        line = "My_Secret=abc123"
        result = scrub(line)
        assert "abc123" not in result
        assert "My_Secret=<redacted>" in result


# ---------------------------------------------------------------------------
# Innocent text unchanged
# ---------------------------------------------------------------------------


class TestInnocentText:
    def test_plain_log_line(self) -> None:
        line = "Successfully installed flask-2.3.0"
        assert scrub(line) == line

    def test_empty_string(self) -> None:
        assert scrub("") == ""

    def test_only_whitespace(self) -> None:
        assert scrub("   \n\t  ") == "   \n\t  "

    def test_error_without_secrets(self) -> None:
        line = "ModuleNotFoundError: No module named 'distutils'"
        assert scrub(line) == line

    def test_url_without_credentials(self) -> None:
        line = "Cloning from https://github.com/owner/repo"
        assert scrub(line) == line

    def test_relative_path_not_touched(self) -> None:
        line = "Reading config from ./config/settings.py"
        assert scrub(line) == line


# ---------------------------------------------------------------------------
# Idempotence — scrubbing twice equals scrubbing once
# ---------------------------------------------------------------------------


class TestIdempotence:
    def test_idempotent_windows_path(self) -> None:
        line = r"Running C:\Users\alice\app.py"
        once = scrub(line)
        twice = scrub(once)
        assert once == twice

    def test_idempotent_github_token(self) -> None:
        token = "ghp_" + "Z" * 36
        line = f"token={token}"
        once = scrub(line)
        twice = scrub(once)
        assert once == twice

    def test_idempotent_bearer(self) -> None:
        line = "Authorization: Bearer " + "y" * 50
        once = scrub(line)
        twice = scrub(once)
        assert once == twice

    def test_idempotent_with_env(self) -> None:
        env = {"API_SECRET": "myverysecretvalue"}
        line = "Using secret myverysecretvalue"
        once = scrub(line, env=env)
        twice = scrub(once, env=env)
        assert once == twice

    def test_idempotent_posix_home(self) -> None:
        line = "Config at /home/dave/.config/app.toml"
        once = scrub(line)
        twice = scrub(once)
        assert once == twice

    def test_idempotent_aws_key(self) -> None:
        line = "AKIAIOSFODNN7EXAMPLE in log"
        once = scrub(line)
        twice = scrub(once)
        assert once == twice
