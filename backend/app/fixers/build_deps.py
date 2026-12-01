"""preinstall-build-dep: install a missing build-time module before the main install.

The patch has no file edits. It asks the sandbox to ``pip install`` the missing module
(mapped from import name to PyPI name), plus ``setuptools`` and ``wheel``, and to run the
main install with ``--no-build-isolation`` so builds see those packages.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.fixers.base import EnvChanges, FailureContext, Patch, is_strict_requirement

UNDECLARED_BUILD_CAUSE = "undeclared-build-dependency"
REMOVED_STDLIB_CAUSE = "removed-stdlib"

_MODULE_RE = re.compile(r"ModuleNotFoundError: No module named '([^'\r\n]+)'")
_SKIP_MODULES = frozenset({"pip", "setuptools", "wheel", "distutils", "pkg_resources"})
_BASE_PACKAGES = ("setuptools", "wheel")

# import name -> PyPI name
IMPORT_TO_PYPI: dict[str, str] = {
    "yaml": "PyYAML",
    "PIL": "Pillow",
    "cv2": "opencv-python-headless",
    "bs4": "beautifulsoup4",
    "sklearn": "scikit-learn",
    "jupyterpip": "jupyter-pip",  # to validate with a real install
}


def pypi_name(import_name: str) -> str:
    """PyPI project name for a top-level import name (identity if not in the table)."""
    return IMPORT_TO_PYPI.get(import_name, import_name)


def _first_missing_module(log_text: str) -> tuple[str, str] | None:
    """(top-level module, log line) of the first missing module not in the skip set."""
    for m in _MODULE_RE.finditer(log_text):
        top = m.group(1).split(".", 1)[0]
        if top and top not in _SKIP_MODULES:
            return top, m.group(0)
    return None


def _evidence(failure: FailureContext, fallback: str) -> str:
    for signal in failure.signals:
        if signal.cause == failure.primary_cause and signal.evidence:
            return signal.evidence[0]
    return fallback


class PreinstallBuildDep:
    id = "preinstall-build-dep"

    def matches(self, failure: FailureContext) -> bool:
        return failure.primary_cause in (UNDECLARED_BUILD_CAUSE, REMOVED_STDLIB_CAUSE)

    def plan(self, workspace: Path, failure: FailureContext) -> Patch | None:
        if failure.primary_cause == REMOVED_STDLIB_CAUSE:
            packages = _BASE_PACKAGES
            line = next(
                (m.group(0) for m in _MODULE_RE.finditer(failure.log_text)), "distutils is missing"
            )
            description = "Preinstall setuptools and wheel (replaces removed distutils)"
        elif failure.primary_cause == UNDECLARED_BUILD_CAUSE:
            found = _first_missing_module(failure.log_text)
            if found is None:
                return None
            module, line = found
            name = pypi_name(module)
            packages = (name, *_BASE_PACKAGES)
            description = f"Preinstall build dependency {name} (import {module!r}) before installing"
        else:
            return None

        if not all(is_strict_requirement(p) for p in packages):
            return None
        return Patch(
            fixer_id=self.id,
            description=description,
            evidence=_evidence(failure, line),
            env=EnvChanges(pip_preinstall=packages, pip_flags=("--no-build-isolation",)),
        )
