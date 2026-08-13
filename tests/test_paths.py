"""Tests for per-user runtime path selection."""

import os
import tempfile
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
    isolated_runtime_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    sample_confirmations: list[str],
) -> None:
    # An absurdly long XDG_RUNTIME_DIR would blow past the AF_UNIX limit, so
    # runtime_dir must skip it and fall back to the (short) TMPDIR instead.
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/" + "x" * 120)
    monkeypatch.setenv("TMPDIR", str(isolated_runtime_dir))
    assert paths.runtime_dir() == isolated_runtime_dir / _agent_dir_name()
    assert len(str(paths.socket_path())) <= paths.MAX_SOCK_PATH
    sample_confirmations.append(
        "socket path confirmed: over-long XDG_RUNTIME_DIR falls back to TMPDIR"
    )


def test_candidate_bases_prefers_xdg_then_tmpdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setenv("TMPDIR", "/scratch/build")
    assert list(paths.candidate_bases()) == [
        "/run/user/1000",
        "/scratch/build",
        tempfile.gettempdir(),
    ]


def test_candidate_bases_falls_back_to_system_temp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Neither env var set (a bare `su -` shell, say): the only candidate left
    # is the system temp dir, which we never hardcode as "/tmp".
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("TMPDIR", raising=False)
    assert list(paths.candidate_bases()) == [tempfile.gettempdir()]


def test_runtime_dir_last_resort_when_nothing_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Every candidate blows the AF_UNIX length cap. runtime_dir still returns
    # a path (bind() will fail loudly later) rather than raising here.
    too_long = "/" + "x" * 120
    monkeypatch.setenv("XDG_RUNTIME_DIR", too_long)
    monkeypatch.setenv("TMPDIR", too_long)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: too_long)
    assert paths.runtime_dir() == Path(too_long) / _agent_dir_name()
    assert len(str(paths.socket_path())) > paths.MAX_SOCK_PATH


def test_socket_and_pid_live_in_runtime_dir() -> None:
    directory = paths.runtime_dir()
    assert paths.socket_path() == directory / paths.SOCK_NAME
    assert paths.pid_path() == directory / paths.PID_NAME


def test_create_makes_private_directory() -> None:
    directory = paths.runtime_dir(create=True)
    assert directory.is_dir()
    assert os.stat(directory).st_mode & 0o777 == 0o700
