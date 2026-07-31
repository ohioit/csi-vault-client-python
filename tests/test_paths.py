"""Tests for per-user runtime path selection."""

import os
from pathlib import Path

import pytest

from csi_vault_client import paths


def _agent_dir_name() -> str:
    return f"{paths.DIR_PREFIX}-{os.getuid()}"


def test_uses_xdg_runtime_dir_when_it_fits(
    isolated_runtime_dir: Path,
) -> None:
    # The autouse fixture already points XDG_RUNTIME_DIR at a short base.
    assert paths.runtime_dir() == isolated_runtime_dir / _agent_dir_name()


def test_falls_back_when_socket_path_too_long(
    isolated_runtime_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An absurdly long XDG_RUNTIME_DIR would blow past the AF_UNIX limit, so
    # runtime_dir must skip it and fall back to the (short) TMPDIR instead.
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/" + "x" * 120)
    monkeypatch.setenv("TMPDIR", str(isolated_runtime_dir))
    assert paths.runtime_dir() == isolated_runtime_dir / _agent_dir_name()
    assert len(str(paths.socket_path())) <= paths.MAX_SOCK_PATH


def test_socket_and_pid_live_in_runtime_dir() -> None:
    directory = paths.runtime_dir()
    assert paths.socket_path() == directory / paths.SOCK_NAME
    assert paths.pid_path() == directory / paths.PID_NAME


def test_create_makes_private_directory() -> None:
    directory = paths.runtime_dir(create=True)
    assert directory.is_dir()
    assert os.stat(directory).st_mode & 0o777 == 0o700
