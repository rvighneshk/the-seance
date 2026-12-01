"""Autopsy build stage: generate the marker-delimited script, run it, parse the output.

The script mirrors ``tomb-tools/vet_tomb.py::CONTAINER_SCRIPT``. Stages are delimited
by markers (``##STAGE install``, ``##EXIT_INSTALL <n>``, ``##STAGE compile``,
``##EXIT_COMPILE <n>``) so exit codes can be parsed from the merged output.

A ``BuildRecipe`` lets the Ritual add pre-installed requirements and pip flags. With an
empty recipe the script is the same as the plain vet_tomb script.

Log lines are emitted after the run finishes (not live), and are NOT scrubbed here;
the caller must scrub ``output`` and event lines before they leave the backend.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.autopsy.events import BuildDone, BuildLog, BuildStarted
from app.autopsy.models import Limits
from app.sandbox.runner import VENV_CONTAINER_PATH, Mount, SandboxRunner

TIMEOUT_MARKER = "__TIMEOUT__"
DEFAULT_BASE_IMAGE = "python:3.12-slim"
DEFAULT_VENV_DIR = "/tmp/venv"
ALLOWED_VENV_DIRS = frozenset({DEFAULT_VENV_DIR, VENV_CONTAINER_PATH})
ALLOWED_PIP_FLAGS = frozenset({"--no-build-isolation", "--prefer-binary"})

# name[extras] followed by optional comma-separated version specifiers, no spaces,
# no URLs, no "@", no leading "-" (so it can never be read as a pip option).
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_EXTRAS = r"(?:\[[A-Za-z0-9._,-]+\])?"
_SPEC = r"(?:===|==|~=|!=|<=|>=|<|>)[A-Za-z0-9.*+!_-]+"
_REQUIREMENT_RE = re.compile(rf"^{_NAME}{_EXTRAS}(?:{_SPEC}(?:,{_SPEC})*)?$")

_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]*(?::[A-Za-z0-9._-]+)?$")

_PIP_BASE = "pip install --no-input --disable-pip-version-check"
_COMPILE_CMD = (
    r"python -m compileall -q -x '/(build|dist|\.git|node_modules|tests?|templates|docs?)/' . "
    "2>&1 | head -n 200"
)

_RE_EXIT_INSTALL = re.compile(r"##EXIT_INSTALL (-?\d+)")
_RE_EXIT_COMPILE = re.compile(r"##EXIT_COMPILE (-?\d+)")
_RE_SYNTAX = re.compile(r"SyntaxError|Sorry: ")
_COMPILE_MARKER = "##STAGE compile"


class BuildRecipe(BaseModel):
    """Extra steps for the build: requirements installed first, pip flags, base image."""

    model_config = ConfigDict(frozen=True)

    pip_preinstall: tuple[str, ...] = ()
    pip_flags: tuple[str, ...] = ()
    base_image: str = Field(default=DEFAULT_BASE_IMAGE)

    @field_validator("pip_preinstall")
    @classmethod
    def _check_preinstall(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for req in value:
            if not _REQUIREMENT_RE.fullmatch(req):
                raise ValueError(f"invalid pip requirement: {req!r}")
        return value

    @field_validator("pip_flags")
    @classmethod
    def _check_flags(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for flag in value:
            if flag not in ALLOWED_PIP_FLAGS:
                raise ValueError(f"pip flag not allowed: {flag!r}")
        return value

    @field_validator("base_image")
    @classmethod
    def _check_image(cls, value: str) -> str:
        if not _IMAGE_RE.fullmatch(value):
            raise ValueError(f"invalid base image: {value!r}")
        return value


class BuildResult(BaseModel):
    """Parsed outcome of one build run."""

    model_config = ConfigDict(frozen=True)

    install_exit: int | None
    compile_exit: int | None
    syntax_errors: int
    timed_out: bool
    tool_error: bool
    output: str

    def tail(self, n: int = 8000) -> str:
        """Last ``n`` characters of the output (root-cause errors sit at the end)."""
        return self.output[-n:] if n > 0 else ""


def build_script(
    install_manifest: str | None,
    recipe: BuildRecipe,
    venv_dir: str = DEFAULT_VENV_DIR,
) -> str:
    """Return the bash script for the build, shaped like vet_tomb.CONTAINER_SCRIPT.

    With ``venv_dir="/venv"`` (a shared named volume) the directory is emptied first,
    so packages from an earlier attempt can never survive a reverted patch.
    """
    if venv_dir not in ALLOWED_VENV_DIRS:
        raise ValueError(f"venv_dir not allowed: {venv_dir!r}")
    flags = "".join(f" {flag}" for flag in recipe.pip_flags)

    if install_manifest == "requirements.txt":
        install = [f"{_PIP_BASE}{flags} -r requirements.txt"]
    elif install_manifest in ("pyproject.toml", "setup.py"):
        install = [f"{_PIP_BASE}{flags} ."]
    else:
        install = None

    lines = ["set -u", "exec 2>&1"]
    if venv_dir == VENV_CONTAINER_PATH:
        lines.append(f"find {venv_dir} -mindepth 1 -delete")
    lines += [
        f"python -m venv {venv_dir}",
        f". {venv_dir}/bin/activate",
        'echo "##STAGE install"',
    ]
    if install is None:
        lines += ['echo "##NO_INSTALLABLE_MANIFEST"', "false"]
    else:
        # One pip call per pre-install requirement, chained so the first failure
        # decides ##EXIT_INSTALL. Requirements are single-quoted; the validator
        # guarantees they contain no quote characters.
        chain = [f"{_PIP_BASE} '{req}'" for req in recipe.pip_preinstall] + install
        lines.append(" && \\\n".join(chain))
    lines += [
        'echo "##EXIT_INSTALL $?"',
        'echo "##STAGE compile"',
        _COMPILE_CMD,
        'echo "##EXIT_COMPILE ${PIPESTATUS[0]}"',
    ]
    return "\n".join(lines) + "\n"


def _parse_exit(pattern: re.Pattern[str], text: str) -> int | None:
    match = pattern.search(text)
    return int(match.group(1)) if match else None


def parse_output(output: str, *, timed_out: bool) -> BuildResult:
    """Build a BuildResult from merged output. ``output`` already carries the timeout marker."""
    _, found, compile_part = output.partition(_COMPILE_MARKER)
    syntax_errors = len(_RE_SYNTAX.findall(compile_part)) if found else 0
    return BuildResult(
        install_exit=_parse_exit(_RE_EXIT_INSTALL, output),
        compile_exit=_parse_exit(_RE_EXIT_COMPILE, output),
        syntax_errors=syntax_errors,
        timed_out=timed_out,
        tool_error=not output.strip() and not timed_out,
        output=output,
    )


def run_build(
    workspace: Path,
    install_manifest: str | None,
    recipe: BuildRecipe,
    runner: SandboxRunner,
    limits: Limits,
    emit: Callable[[BaseModel], None] | None = None,
    venv_volume: str | None = None,
) -> BuildResult:
    """Run the build in the sandbox, emit build.* events, and return the parsed result.

    With ``venv_volume`` the virtualenv lives in that named volume at ``/venv`` so a
    later container (the boot check) can use it. Without it the venv is throw-away.
    """
    send: Callable[[BaseModel], None] = emit if emit is not None else (lambda _event: None)

    send(BuildStarted(install_manifest=install_manifest))
    if venv_volume is None:
        run = runner.run(workspace, build_script(install_manifest, recipe), limits)
    else:
        mount = Mount(volume=venv_volume, container_path=VENV_CONTAINER_PATH)
        script = build_script(install_manifest, recipe, VENV_CONTAINER_PATH)
        run = runner.run(workspace, script, limits, (mount,))

    output = run.stdout + run.stderr
    if run.timed_out:
        output += f"\n{TIMEOUT_MARKER}"
    result = parse_output(output, timed_out=run.timed_out)

    for line in output.splitlines():
        if line.strip():
            send(BuildLog(line=line))
    send(
        BuildDone(
            install_exit=result.install_exit,
            compile_exit=result.compile_exit,
            timed_out=result.timed_out,
            duration_s=run.duration_s,
        )
    )
    return result
