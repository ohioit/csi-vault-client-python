"""In-memory Ansible vault password agent.

Holds each vault-id's password in RAM only and serves it to the vault client
over a per-user Unix domain socket. Nothing is written to disk: the secrets
live in this process's memory and vanish when it stops (logout, container
teardown, ``stop``, or ``--ttl`` expiry). Think ``ssh-agent``, but for
``ansible-vault`` passwords.

Subcommands::

    start [LABELS...] [--ttl MIN] [--reprompt]
        Prompt once per identity, then detach into a background daemon.
        Re-priming stops any existing agent first. Secrets expire after 8
        hours by default so they never sit in RAM forever; ``--ttl 0``
        disables expiry.
    status
        Show whether the agent is running and which identities it holds.
    stop
        Shut the agent down and wipe its memory.

Identities come from ``$ANSIBLE_VAULT_IDENTITY_LIST`` (the same value Ansible
reads), e.g. ``dev@/path/vault-client.pyz,prod@/path/vault-client.pyz``; we take
the label before each ``@``. Labels may also be passed explicitly.

Pure standard library -- no third-party dependencies.
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import os
import signal
import socket
import struct
import sys
import time
from collections.abc import Mapping
from typing import Any, NoReturn

from csi_vault_client import protocol
from csi_vault_client.paths import pid_path, runtime_dir, socket_path

LISTEN_BACKLOG = 16
SOCKET_UMASK = 0o177  # -> socket created 0600
STOP_POLL_SECONDS = 0.1
STOP_POLL_TRIES = 50
SOCKET_WAIT_SECONDS = 5.0
# Cap how long secrets can sit in RAM if someone never signs out. An absolute
# cap from start time (not idle-based); `start --ttl 0` disables it.
DEFAULT_TTL_MINUTES = 8 * 60


# --------------------------------------------------------------------------- #
# Identity list and prompting
# --------------------------------------------------------------------------- #
def parse_labels() -> list[str]:
    """Derive vault-id labels from ``$ANSIBLE_VAULT_IDENTITY_LIST``."""
    raw = os.environ.get("ANSIBLE_VAULT_IDENTITY_LIST", "").strip()
    if not raw:
        die(
            "ANSIBLE_VAULT_IDENTITY_LIST is not set.\n"
            "  Are you inside the mise environment? Try `mise trust` /\n"
            "  `mise install`, or pass labels: `mise run vault -- dev prod`."
        )
    labels: list[str] = []
    for item in raw.split(","):
        entry = item.strip()
        if not entry:
            continue
        label = entry.split("@", 1)[0].strip()
        if label and label not in labels:
            labels.append(label)
    if not labels:
        die("No vault identities found in ANSIBLE_VAULT_IDENTITY_LIST.")
    return labels


def prompt_secrets(labels: list[str], reprompt: bool = False) -> dict[str, str]:
    """Prompt on the controlling terminal once per identity."""
    secrets: dict[str, str] = {}
    print(f"Priming vault agent for: {', '.join(labels)}", file=sys.stderr)
    for label in labels:
        while True:
            entered = getpass.getpass(f"  Vault password for '{label}': ")
            if not entered:
                print(
                    "    (empty -- try again, or Ctrl-C to abort)",
                    file=sys.stderr,
                )
                continue
            confirm = reprompt and entered != getpass.getpass(
                f"  confirm '{label}': "
            )
            if confirm:
                print(
                    "    passwords did not match -- try again",
                    file=sys.stderr,
                )
                continue
            secrets[label] = entered
            break
    return secrets


# --------------------------------------------------------------------------- #
# Request handling
# --------------------------------------------------------------------------- #
def _peer_is_owner(conn: socket.socket) -> bool:
    """Verify the peer's UID on Linux (defence in depth on the 0700 dir).

    macOS lacks ``SO_PEERCRED``; there we rely on the 0700 directory and 0600
    socket, which already stop any other user from connecting.
    """
    peercred = getattr(socket, "SO_PEERCRED", None)
    if peercred is None:
        return True
    try:
        raw = conn.getsockopt(
            socket.SOL_SOCKET, peercred, struct.calcsize("3i")
        )
    except OSError:
        return True
    _pid, uid, _gid = struct.unpack("3i", raw)
    return int(uid) == os.getuid()


def _reply(
    req: Mapping[str, Any], secrets: Mapping[str, str]
) -> dict[str, object]:
    """Build a response object for one decoded request."""
    op = req.get("op")
    if op == protocol.OP_GET:
        label = req.get("label", "")
        if label in secrets:
            return {"ok": True, "password": secrets[label]}
        return {
            "ok": False,
            "error": f"no password cached for vault-id '{label}'",
        }
    if op == protocol.OP_LIST:
        return {"ok": True, "labels": sorted(secrets)}
    if op == protocol.OP_PING:
        return {"ok": True}
    return {"ok": False, "error": "unknown op"}


def _handle(conn: socket.socket, secrets: Mapping[str, str]) -> None:
    conn.settimeout(protocol.CONN_TIMEOUT)
    if not _peer_is_owner(conn):
        conn.sendall(protocol.encode({"ok": False, "error": "unauthorized"}))
        return
    line = protocol.recv_line(conn)
    if not line:
        return
    try:
        req = json.loads(line.decode())
    except ValueError:
        conn.sendall(protocol.encode({"ok": False, "error": "bad request"}))
        return
    conn.sendall(protocol.encode(_reply(req, secrets)))


# --------------------------------------------------------------------------- #
# The daemon
# --------------------------------------------------------------------------- #
def _remove_runtime_files() -> None:
    for path in (socket_path(), pid_path()):
        with contextlib.suppress(OSError):
            path.unlink()


def _shutdown(_signum: int = 0, _frame: object = None) -> NoReturn:
    """Signal handler / TTL expiry: wipe runtime files and exit."""
    _remove_runtime_files()
    os._exit(0)


def _serve(
    srv: socket.socket, secrets: Mapping[str, str], ttl: int
) -> NoReturn:
    """Accept loop. Exits the process on signal or TTL expiry."""
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    deadline = time.monotonic() + ttl if ttl else None
    while True:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _shutdown()
            srv.settimeout(remaining)
        try:
            conn, _ = srv.accept()
        except TimeoutError:
            _shutdown()
        except OSError:
            # Transient accept error (e.g. EINTR). If the TTL has since
            # elapsed, honor it; otherwise back off briefly and keep serving.
            if deadline is not None and time.monotonic() >= deadline:
                _shutdown()
            time.sleep(0.01)
            continue
        try:
            with contextlib.suppress(OSError):
                _handle(conn, secrets)
        finally:
            conn.close()


def _bind_socket() -> socket.socket:
    sock_file = socket_path()
    with contextlib.suppress(FileNotFoundError):
        sock_file.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(SOCKET_UMASK)
    try:
        srv.bind(str(sock_file))
    finally:
        os.umask(old)
    srv.listen(LISTEN_BACKLOG)
    return srv


def _daemonize_and_serve(secrets: Mapping[str, str], ttl: int) -> NoReturn:
    """Run in ``start_daemon``'s child: detach fully, then serve forever."""
    os.setsid()
    if os.fork() > 0:
        os._exit(0)  # intermediate child exits; grandchild is the daemon
    try:
        srv = _bind_socket()
    except OSError as exc:
        print(
            f"vault-agent: failed to bind {socket_path()}: {exc}",
            file=sys.stderr,
        )
        os._exit(1)
    pid_path().write_text(str(os.getpid()))
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)
    if devnull > 2:
        os.close(devnull)
    os.chdir("/")
    _serve(srv, secrets, ttl)


# --------------------------------------------------------------------------- #
# Lifecycle helpers
# --------------------------------------------------------------------------- #
def read_pid() -> int | None:
    try:
        return int(pid_path().read_text().strip())
    except (FileNotFoundError, ValueError):  # fmt: skip
        return None


def agent_alive() -> bool:
    pid = read_pid()
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_socket(timeout: float = SOCKET_WAIT_SECONDS) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if socket_path().exists():
            with contextlib.suppress(OSError):
                reply = protocol.request(
                    socket_path(), {"op": protocol.OP_PING}, timeout=1.0
                )
                if reply.get("ok"):
                    return True
        time.sleep(0.05)
    return False


def start_daemon(secrets: Mapping[str, str], ttl: int) -> bool:
    """Fork the daemon, wait for its socket, and report whether it came up.

    Prompting is deliberately kept out of here so the daemon lifecycle can be
    exercised in tests without a TTY.
    """
    pid = os.fork()
    if pid == 0:
        _daemonize_and_serve(secrets, ttl)  # never returns
    os.waitpid(pid, 0)  # reap the intermediate child
    return wait_for_socket()


def _stop(quiet: bool = False) -> int:
    pid = read_pid()
    if pid is None or not agent_alive():
        _remove_runtime_files()
        if not quiet:
            print("Vault agent: not running.")
        return 0
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    for _ in range(STOP_POLL_TRIES):
        if not agent_alive():
            break
        time.sleep(STOP_POLL_SECONDS)
    _remove_runtime_files()
    if not quiet:
        print("Vault agent stopped; cached passwords wiped from memory.")
    return 0


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #
def _format_minutes(minutes: int) -> str:
    """Render a minute count as a short duration (480 -> '8h')."""
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def cmd_start(args: argparse.Namespace) -> int:
    runtime_dir(create=True)  # ensure the 0700 dir exists first
    labels = list(args.labels) if args.labels else parse_labels()
    if agent_alive():
        _stop(quiet=True)  # re-prime fresh
    secrets = prompt_secrets(labels, reprompt=bool(args.reprompt))
    ttl_minutes = int(args.ttl)  # default 8h; 0 disables expiry
    if not start_daemon(secrets, ttl_minutes * 60):
        print(
            "✗ Vault agent failed to start (socket never came up).",
            file=sys.stderr,
        )
        return 1
    count = len(secrets)
    noun = "identity" if count == 1 else "identities"
    print(
        f"✓ Vault agent running -- {count} {noun} cached: {', '.join(secrets)}"
    )
    if ttl_minutes:
        print(
            f"  Auto-expires after {_format_minutes(ttl_minutes)} "
            "(`--ttl 0` disables)."
        )
    else:
        print("  No auto-expiry. Runs until logout or `vault:clear`.")
    print("  Run your playbooks as usual. `mise run vault:clear` wipes it.")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    if not agent_alive():
        # Reporting "not running" is a success, not a failure: exit 0 so a
        # wrapping `mise run vault:status` does not print an error banner.
        print("Vault agent: not running. Run `mise run vault` to start it.")
        return 0
    try:
        reply = protocol.request(socket_path(), {"op": protocol.OP_LIST})
    except OSError as exc:
        print(
            f"Vault agent: pid {read_pid()} alive but socket "
            f"unreachable ({exc})."
        )
        return 1
    labels = [str(item) for item in reply.get("labels", [])]
    print(f"Vault agent: running (pid {read_pid()}).")
    shown = ", ".join(labels) if labels else "(none)"
    print(f"  Cached identities: {shown}")
    return 0


def cmd_stop(_args: argparse.Namespace) -> int:
    return _stop()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def die(msg: str) -> NoReturn:
    print(f"vault-agent: {msg}", file=sys.stderr)
    raise SystemExit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="In-memory Ansible vault password agent."
    )
    sub = parser.add_subparsers(dest="cmd")

    start = sub.add_parser(
        "start", help="prompt for identities and start the agent"
    )
    start.add_argument(
        "labels", nargs="*", help="explicit vault-id labels (else from env)"
    )
    start.add_argument(
        "--ttl",
        type=int,
        default=DEFAULT_TTL_MINUTES,
        metavar="MIN",
        help="forget everything after MIN minutes "
        "(default: %(default)s; 0 disables)",
    )
    start.add_argument(
        "--reprompt",
        action="store_true",
        help="ask for each password twice to catch typos",
    )
    start.set_defaults(func=cmd_start)

    sub.add_parser("status", help="show agent state").set_defaults(
        func=cmd_status
    )
    sub.add_parser("stop", help="stop the agent and wipe memory").set_defaults(
        func=cmd_stop
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return 2
    try:
        return int(func(args))
    except KeyboardInterrupt:
        print("\naborted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
