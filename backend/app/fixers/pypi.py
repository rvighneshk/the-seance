"""PyPI existence lookup used by relax-pins.

``PyPIClient.exists(name)`` returns True/False when PyPI answered, and None when the
lookup failed (network error, timeout, unexpected status, unusable name). Callers must
never treat None as "does not exist".

Only the injected client touches the network; tests use :class:`FakePyPIClient`.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from collections.abc import Iterable
from typing import Protocol, runtime_checkable
from urllib.parse import quote

from app.fixers.pins import normalize_name

_BASE_URL = "https://pypi.org/pypi/"
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
DEFAULT_TIMEOUT = 5.0


@runtime_checkable
class PyPIClient(Protocol):
    def exists(self, name: str) -> bool | None:
        """True if the project exists, False if PyPI says it does not, None if unknown."""
        ...


class HttpPyPIClient:
    """Looks a project up at ``https://pypi.org/pypi/<name>/json`` with a short timeout."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._timeout = timeout

    def exists(self, name: str) -> bool | None:
        if _NAME_RE.fullmatch(name) is None:
            return None
        url = f"{_BASE_URL}{quote(normalize_name(name), safe='')}/json"
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return True if response.status == 200 else None
        except urllib.error.HTTPError as err:
            return False if err.code == 404 else None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return None


class FakePyPIClient:
    """In-memory client for tests. Names are compared after PEP 503 normalization."""

    def __init__(self, existing: Iterable[str] = (), *, unavailable: bool = False) -> None:
        self._existing = {normalize_name(n) for n in existing}
        self._unavailable = unavailable
        self.calls: list[str] = []

    def exists(self, name: str) -> bool | None:
        self.calls.append(name)
        if self._unavailable:
            return None
        return normalize_name(name) in self._existing
