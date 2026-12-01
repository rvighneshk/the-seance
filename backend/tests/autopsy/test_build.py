"""Tests for app/autopsy/build.py (task 8 and 8.1, plus BuildRecipe from the ritual design)."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.autopsy.build import (  # noqa: E402
    _REQUIREMENT_RE,
    BuildRecipe,
    BuildResult,
    build_script,
    run_build,
)
from app.autopsy.events import BuildDone, BuildLog, BuildStarted  # noqa: E402
from app.autopsy.models import Limits, RunResult  # noqa: E402
from app.sandbox.runner import DockerRunner, FakeRunner  # noqa: E402

WORKSPACE = Path("fake-workspace")
LIMITS = Limits()
EMPTY = BuildRecipe()

OK_LOG = (
    "##STAGE install\nCollecting six\nSuccessfully installed six-1.16.0\n##EXIT_INSTALL 0\n"
    "##STAGE compile\n##EXIT_COMPILE 0\n"
)
INSTALL_FAIL_LOG = (
    "##STAGE install\nERROR: No matching distribution found for nope\n##EXIT_INSTALL 1\n"
    "##STAGE compile\n##EXIT_COMPILE 0\n"
)
COMPILE_FAIL_LOG = (
    "##STAGE install\nSuccessfully installed six-1.16.0\n##EXIT_INSTALL 0\n"
    "##STAGE compile\n"
    "*** Error compiling './a.py'...\n  File \"./a.py\", line 1\n"
    "    print \"x\"\n    ^^^^^^^\nSyntaxError: Missing parentheses in call to 'print'.\n"
    "Sorry: TabError: inconsistent use of tabs\n"
    "##EXIT_COMPILE 1\n"
)


def _run(stdout: str, *, stderr: str = "", timed_out: bool = False) -> RunResult:
    return RunResult(
        stdout=stdout,
        stderr=stderr,
        exit_code=None if timed_out else 0,
        timed_out=timed_out,
        duration_s=1.5,
    )


def _build(
    stdout: str,
    *,
    timed_out: bool = False,
    recipe: BuildRecipe = EMPTY,
    emit: object = None,
) -> tuple[BuildResult, FakeRunner]:
    runner = FakeRunner([_run(stdout, timed_out=timed_out)])
    result = run_build(WORKSPACE, "requirements.txt", recipe, runner, LIMITS, emit)  # type: ignore[arg-type]
    return result, runner


# --------------------------------------------------------------------------- run_build


def test_success() -> None:
    result, _ = _build(OK_LOG)
    assert (result.install_exit, result.compile_exit) == (0, 0)
    assert result.syntax_errors == 0
    assert not result.timed_out and not result.tool_error
    assert result.output == OK_LOG


def test_install_failure() -> None:
    result, _ = _build(INSTALL_FAIL_LOG)
    assert result.install_exit == 1
    assert result.compile_exit == 0
    assert not result.tool_error


def test_compile_failure_with_install_ok() -> None:
    result, _ = _build(COMPILE_FAIL_LOG)
    assert result.install_exit == 0
    assert result.compile_exit == 1
    assert result.syntax_errors == 2  # one SyntaxError line + one "Sorry:" line


def test_syntax_errors_in_install_part_are_not_counted() -> None:
    log = "##STAGE install\nSyntaxError in setup\n##EXIT_INSTALL 1\n##STAGE compile\n##EXIT_COMPILE 0\n"
    result, _ = _build(log)
    assert result.syntax_errors == 0


def test_empty_output_is_tool_error() -> None:
    result, _ = _build("")
    assert result.tool_error
    assert not result.timed_out
    assert result.install_exit is None and result.compile_exit is None


def test_timeout_sets_flag_and_marker() -> None:
    result, _ = _build("##STAGE install\nCollecting x\n", timed_out=True)
    assert result.timed_out
    assert not result.tool_error
    assert result.output.endswith("\n__TIMEOUT__")
    assert result.install_exit is None


def test_timeout_with_no_output_is_not_tool_error() -> None:
    result, _ = _build("", timed_out=True)
    assert result.timed_out and not result.tool_error
    assert result.output == "\n__TIMEOUT__"


def test_stderr_is_part_of_output() -> None:
    runner = FakeRunner([_run("##STAGE install\n", stderr="boom\n")])
    result = run_build(WORKSPACE, "requirements.txt", EMPTY, runner, LIMITS)
    assert "boom" in result.output


def test_replacement_characters_survive() -> None:
    result, _ = _build(OK_LOG + "bad byte \ufffd here\n")
    assert "\ufffd" in result.output


def test_tail_keeps_last_characters() -> None:
    result, _ = _build("x" * 20000 + "ROOT CAUSE")
    tail = result.tail(8000)
    assert len(tail) == 8000
    assert tail.endswith("ROOT CAUSE")
    assert result.tail() == tail
    assert len(result.output) == 20010


def test_runner_receives_script_and_workspace() -> None:
    recipe = BuildRecipe(pip_preinstall=("setuptools<60",))
    _, runner = _build(OK_LOG, recipe=recipe)
    assert runner.calls[0].workspace == WORKSPACE
    assert runner.calls[0].script == build_script("requirements.txt", recipe)
    assert runner.calls[0].limits == LIMITS


def test_events_order_and_non_empty_lines_only() -> None:
    events: list[BaseModel] = []
    _build("##STAGE install\n\n   \nline two\n##EXIT_INSTALL 0\n", emit=events.append)
    assert isinstance(events[0], BuildStarted)
    assert events[0].install_manifest == "requirements.txt"
    logs = [e.line for e in events if isinstance(e, BuildLog)]
    assert logs == ["##STAGE install", "line two", "##EXIT_INSTALL 0"]
    assert isinstance(events[-1], BuildDone)
    assert events[-1].install_exit == 0 and events[-1].compile_exit is None
    assert all(isinstance(e, BuildLog) for e in events[1:-1])


def test_timeout_events_include_marker_line() -> None:
    events: list[BaseModel] = []
    _build("##STAGE install\n", timed_out=True, emit=events.append)
    assert [e.line for e in events if isinstance(e, BuildLog)][-1] == "__TIMEOUT__"
    done = events[-1]
    assert isinstance(done, BuildDone) and done.timed_out


def test_build_result_is_frozen() -> None:
    result, _ = _build(OK_LOG)
    with pytest.raises(ValidationError):
        result.install_exit = 5  # type: ignore[misc]


# --------------------------------------------------------------------------- script


def test_script_structure() -> None:
    script = build_script("requirements.txt", EMPTY)
    lines = script.splitlines()
    assert lines[0] == "set -u"
    assert lines[1] == "exec 2>&1"
    assert "##STAGE install" in script and "##STAGE compile" in script
    assert script.index("##STAGE install") < script.index("##EXIT_INSTALL") < script.index("##STAGE compile")
    assert script.index("##STAGE compile") < script.index("##EXIT_COMPILE")
    assert "${PIPESTATUS[0]}" in script


def test_manifest_selects_install_command() -> None:
    base = "pip install --no-input --disable-pip-version-check"
    assert f"{base} -r requirements.txt\n" in build_script("requirements.txt", EMPTY)
    assert f"{base} .\n" in build_script("pyproject.toml", EMPTY)
    assert f"{base} .\n" in build_script("setup.py", EMPTY)


@pytest.mark.parametrize("manifest", [None, "Pipfile", "other.txt"])
def test_no_installable_manifest(manifest: str | None) -> None:
    script = build_script(manifest, BuildRecipe(pip_preinstall=("six",)))
    assert 'echo "##NO_INSTALLABLE_MANIFEST"\nfalse\n' in script
    assert "pip install" not in script
    assert 'echo "##EXIT_INSTALL $?"' in script


def test_preinstalls_and_flags_in_order() -> None:
    recipe = BuildRecipe(
        pip_preinstall=("setuptools<60", "wheel==0.38.4"),
        pip_flags=("--no-build-isolation", "--prefer-binary"),
    )
    script = build_script("requirements.txt", recipe)
    first = script.index("'setuptools<60'")
    second = script.index("'wheel==0.38.4'")
    main = script.index("--no-build-isolation --prefer-binary -r requirements.txt")
    assert script.index('echo "##STAGE install"') < first < second < main < script.index("##EXIT_INSTALL")
    # flags apply to the main install only
    assert "--no-build-isolation" not in script[:main]


def test_preinstall_failure_stops_main_install() -> None:
    script = build_script("requirements.txt", BuildRecipe(pip_preinstall=("six",)))
    assert "'six' && \\\n" in script


def test_empty_recipe_matches_vet_tomb_script() -> None:
    path = Path(__file__).resolve().parents[3] / "tomb-tools" / "vet_tomb.py"
    spec = importlib.util.spec_from_file_location("vet_tomb_ref", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    vet_lines = module.CONTAINER_SCRIPT.strip().splitlines()
    # vet_tomb selects the manifest in shell (if/elif); we select in Python. Compare the
    # shared lines and the line for the chosen branch.
    ours = build_script("requirements.txt", EMPTY).splitlines()
    shared = [ln for ln in vet_lines if not ln.startswith(("if ", "elif ", "else", "fi", "  "))]
    assert [ln for ln in ours if ln in shared] == shared
    assert "  pip install --no-input --disable-pip-version-check -r requirements.txt" in vet_lines
    assert "pip install --no-input --disable-pip-version-check -r requirements.txt" in ours
    assert len(ours) == len(shared) + 1


def test_empty_recipe_baseline_exact() -> None:
    assert build_script("pyproject.toml", EMPTY) == (
        "set -u\n"
        "exec 2>&1\n"
        "python -m venv /tmp/venv\n"
        ". /tmp/venv/bin/activate\n"
        'echo "##STAGE install"\n'
        "pip install --no-input --disable-pip-version-check .\n"
        'echo "##EXIT_INSTALL $?"\n'
        'echo "##STAGE compile"\n'
        "python -m compileall -q -x '/(build|dist|\\.git|node_modules|tests?|templates|docs?)/' . "
        "2>&1 | head -n 200\n"
        'echo "##EXIT_COMPILE ${PIPESTATUS[0]}"\n'
    )


# --------------------------------------------------------------------------- recipe


@pytest.mark.parametrize("flag", ["--index-url=http://evil", "-e", "--pre", "--no-deps", ""])
def test_invalid_flag_rejected(flag: str) -> None:
    with pytest.raises(ValidationError):
        BuildRecipe(pip_flags=(flag,))


@pytest.mark.parametrize(
    "req",
    [
        "git+https://github.com/a/b.git",
        "https://example.com/pkg.whl",
        "pkg @ https://example.com/pkg.whl",
        "pkg@https://example.com/x",
        "-r other.txt",
        "--index-url=x",
        "pkg; rm -rf /",
        "pkg'x",
        "pkg x",
        "$(id)",
        "",
        "./local",
    ],
)
def test_invalid_requirement_rejected(req: str) -> None:
    with pytest.raises(ValidationError):
        BuildRecipe(pip_preinstall=(req,))


@pytest.mark.parametrize("req", ["six", "setuptools<60", "wheel==0.38.4", "a[b,c]>=1,<2", "Django~=1.11.0"])
def test_valid_requirements_accepted(req: str) -> None:
    assert BuildRecipe(pip_preinstall=(req,)).pip_preinstall == (req,)


def test_recipe_defaults_and_frozen() -> None:
    recipe = BuildRecipe()
    assert recipe.pip_preinstall == () and recipe.pip_flags == ()
    assert recipe.base_image == "python:3.12-slim"
    with pytest.raises(ValidationError):
        recipe.base_image = "x"  # type: ignore[misc]


@pytest.mark.parametrize("image", ["", "python 3", "py;rm", "-v/:/x", "UPPER:1"])
def test_invalid_base_image_rejected(image: str) -> None:
    with pytest.raises(ValidationError):
        BuildRecipe(base_image=image)


valid_requirements = st.from_regex(_REQUIREMENT_RE, fullmatch=True)


@settings(max_examples=200)
@given(
    reqs=st.lists(valid_requirements, unique=True, max_size=6),
    flags=st.lists(st.sampled_from(["--no-build-isolation", "--prefer-binary"]), max_size=3),
    manifest=st.sampled_from(["requirements.txt", "setup.py", "pyproject.toml"]),
)
def test_property_each_preinstall_appears_exactly_once(
    reqs: list[str], flags: list[str], manifest: str
) -> None:
    script = build_script(manifest, BuildRecipe(pip_preinstall=tuple(reqs), pip_flags=tuple(flags)))
    for req in reqs:
        assert script.count(f"'{req}'") == 1


# --------------------------------------------------------------------------- docker


def _docker_ready() -> bool:
    if os.environ.get("RUN_DOCKER_TESTS") != "1" or shutil.which("docker") is None:
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


needs_docker = pytest.mark.skipif(not _docker_ready(), reason="set RUN_DOCKER_TESTS=1 with Docker running")


@pytest.mark.docker
@needs_docker
def test_docker_installs_and_compiles(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    (tmp_path / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    result = run_build(
        tmp_path, "requirements.txt", EMPTY, DockerRunner(), Limits(timeout_s=300)
    )
    assert result.install_exit == 0, result.tail()
    assert result.compile_exit == 0, result.tail()
    assert not result.tool_error and not result.timed_out


@pytest.mark.docker
@needs_docker
def test_docker_python2_syntax_fails_compile(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("six==1.16.0\n", encoding="utf-8")
    (tmp_path / "old.py").write_text('print "x"\n', encoding="utf-8")
    result = run_build(
        tmp_path, "requirements.txt", EMPTY, DockerRunner(), Limits(timeout_s=300)
    )
    assert result.compile_exit not in (0, None), result.tail()
    assert result.syntax_errors >= 1, result.tail()
