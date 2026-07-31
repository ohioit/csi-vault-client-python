"""Filesystem locations shared by the vault agent and client.

The agent and the client independently compute the *same* Unix socket path, or
they cannot find each other. Centralizing that here guarantees they always
agree -- there is no second copy of this logic to drift out of sync.

The socket lives in a per-user ``0700`` directory; that directory is the
primary access control, the same approach ``ssh-agent`` uses. No secret is ever
written here -- only the socket and a pid file.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

SOCK_NAME = "vault-agent.sock"
PID_NAME = "vault-agent.pid"
DIR_PREFIX = "ansible-vault-agent"
# AF_UNIX paths are capped near 104 (macOS) / 108 (Linux) bytes. Stay under.
MAX_SOCK_PATH = 100


def candidate_bases() -> Iterator[str]:
    """Yield base directories in preference order.

    ``$XDG_RUNTIME_DIR`` first (memory-backed and auto-cleaned on Linux), then
    ``$TMPDIR``, then the system temp dir. The final fallback comes from
    ``tempfile.gettempdir()`` so we never hardcode ``/tmp``.
    """
    for env in ("XDG_RUNTIME_DIR", "TMPDIR"):
        val = os.environ.get(env)
        if val:
            yield val
    yield tempfile.gettempdir()


def runtime_dir(create: bool = False) -> Path:
    """Return the per-user runtime directory, creating it ``0700`` if asked.

    We pick the first candidate base whose resulting socket path fits under the
    AF_UNIX length limit, so an unusually long ``$TMPDIR`` cannot break
    ``bind()``. The result is deterministic from the environment, so the agent
    and the client always resolve the same path.
    """
    uid = os.getuid()
    chosen: Path | None = None
    for base in candidate_bases():
        candidate = Path(base) / f"{DIR_PREFIX}-{uid}"
        if len(str(candidate / SOCK_NAME)) <= MAX_SOCK_PATH:
            chosen = candidate
            break
    if chosen is None:  # nothing fit; last resort may still error loudly
        chosen = Path(tempfile.gettempdir()) / f"{DIR_PREFIX}-{uid}"
    if create:
        chosen.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(chosen, 0o700)  # tighten even if it pre-existed
    return chosen


def socket_path() -> Path:
    """Absolute path to the agent's Unix domain socket."""
    return runtime_dir() / SOCK_NAME


def pid_path() -> Path:
    """Absolute path to the agent's pid file."""
    return runtime_dir() / PID_NAME
