"""Shared test fixtures."""

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_runtime_dir(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Path]:
    """Point the agent at a short, private, throwaway runtime directory.

    pytest's ``tmp_path`` is far too long to host an AF_UNIX socket under the
    length cap, so using it would make the agent silently fall back to the
    *real* per-user ``/tmp`` directory -- and tests could then clobber a
    developer's actual running agent. A short ``mkdtemp`` base keeps every test
    fully isolated.
    """
    base = Path(tempfile.mkdtemp(prefix="vc"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(base))
    monkeypatch.delenv("TMPDIR", raising=False)
    try:
        yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)
