"""Tests for the in-memory vault agent: parsing, protocol, and lifecycle.

The autouse ``isolated_runtime_dir`` fixture keeps every test on a private,
throwaway socket directory, so nothing here can touch a real running agent.

The daemon paths (``_serve``, ``_daemonize_and_serve``, ``_shutdown``) end in
``os._exit`` or block forever by design, so they are driven here with a
catchable ``ProcessExit`` stand-in, a scripted listening socket, and a fake
clock -- no forking, no waiting on wall-clock time. The end-to-end test still
exercises the real daemon over a real socket.
"""

import argparse
import getpass
import json
import os
import signal
import socket
from collections.abc import Iterator, Mapping
from typing import Any, NoReturn, cast

import pytest

from csi_vault_client import agent, client, paths, protocol


# --------------------------------------------------------------------------- #
# Test doubles for the process-level daemon paths
# --------------------------------------------------------------------------- #
class ProcessExit(Exception):
    """Stand-in for ``os._exit`` so exit paths can be asserted in-process."""

    def __init__(self, code: int = 0) -> None:
        super().__init__(code)
        self.code = code


@pytest.fixture
def catch_process_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn ``os._exit`` into a catchable exception for one test."""

    def fake_exit(code: int) -> NoReturn:
        raise ProcessExit(code)

    monkeypatch.setattr(os, "_exit", fake_exit)


@pytest.fixture
def keep_signal_handlers() -> Iterator[None]:
    """Restore SIGTERM/SIGINT after a test that runs the accept loop.

    ``_serve`` installs the agent's own handlers; left in place they would
    outlive the test and hijack Ctrl-C for the rest of the session.
    """
    saved = [
        (sig, signal.getsignal(sig)) for sig in (signal.SIGTERM, signal.SIGINT)
    ]
    try:
        yield
    finally:
        for sig, handler in saved:
            signal.signal(sig, handler)


class FakeClock:
    """Deterministic stand-in for the ``time`` module inside the agent.

    ``monotonic`` replays ``readings`` in order and then repeats the last one,
    so TTL arithmetic can be steered without sleeping.
    """

    def __init__(self, *readings: float) -> None:
        self.readings = list(readings) or [0.0]
        self.slept: list[float] = []

    def monotonic(self) -> float:
        if len(self.readings) > 1:
            return self.readings.pop(0)
        return self.readings[0]

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


class FakeListener:
    """Scripted stand-in for the agent's listening socket.

    Each ``accept`` call consumes the next scripted item: an exception is
    raised, anything else is handed back as the accepted connection.
    """

    def __init__(self, *script: object) -> None:
        self.script = list(script)
        self.timeouts: list[float] = []

    def settimeout(self, value: float) -> None:
        self.timeouts.append(value)

    def accept(self) -> tuple[object, str]:
        if not self.script:
            raise AssertionError("accept() called more often than scripted")
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step, ""


def _serve(
    listener: FakeListener, secrets: Mapping[str, str], ttl: int
) -> None:
    """Run the agent's accept loop against a scripted listener."""
    agent._serve(cast(socket.socket, listener), secrets, ttl)


# --------------------------------------------------------------------------- #
# Identity list parsing
# --------------------------------------------------------------------------- #
def test_parse_labels_takes_label_before_at_and_dedupes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "ANSIBLE_VAULT_IDENTITY_LIST",
        "dev@/r/vault-client.pyz, prod@/r/vault-client.pyz, dev@/r/x.py",
    )
    assert agent.parse_labels() == ["dev", "prod"]


def test_parse_labels_plain_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANSIBLE_VAULT_IDENTITY_LIST", "solo")
    assert agent.parse_labels() == ["solo"]


def test_parse_labels_skips_empty_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Hand-edited identity lists collect stray and trailing commas.
    monkeypatch.setenv(
        "ANSIBLE_VAULT_IDENTITY_LIST", "dev@/r/c.py,, ,prod@/r/c.py,"
    )
    assert agent.parse_labels() == ["dev", "prod"]


def test_parse_labels_missing_env_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANSIBLE_VAULT_IDENTITY_LIST", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        agent.parse_labels()
    assert excinfo.value.code == 2


def test_parse_labels_without_any_usable_label_exits(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Non-empty, but every entry is missing the label before the "@".
    monkeypatch.setenv("ANSIBLE_VAULT_IDENTITY_LIST", "@/r/c.py, @/r/x.py")
    with pytest.raises(SystemExit) as excinfo:
        agent.parse_labels()
    assert excinfo.value.code == 2
    assert "No vault identities found" in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Prompting
# --------------------------------------------------------------------------- #
def _fake_getpass(answers: Iterator[str]) -> object:
    def fake(prompt: str = "") -> str:
        return next(answers)

    return fake


def test_prompt_secrets_one_per_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = iter(["pw-a", "pw-b"])
    monkeypatch.setattr(getpass, "getpass", _fake_getpass(answers))
    assert agent.prompt_secrets(["a", "b"]) == {"a": "pw-a", "b": "pw-b"}


def test_prompt_secrets_rejects_empty_then_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = iter(["", "good"])
    monkeypatch.setattr(getpass, "getpass", _fake_getpass(answers))
    assert agent.prompt_secrets(["a"]) == {"a": "good"}


def test_prompt_secrets_reprompt_mismatch_then_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # enter p1, confirm p2 (mismatch) -> retry; enter p3, confirm p3 (match).
    answers = iter(["p1", "p2", "p3", "p3"])
    monkeypatch.setattr(getpass, "getpass", _fake_getpass(answers))
    assert agent.prompt_secrets(["a"], reprompt=True) == {"a": "p3"}


# --------------------------------------------------------------------------- #
# Peer authorization
# --------------------------------------------------------------------------- #
def test_peer_check_accepts_our_own_connection() -> None:
    left, right = socket.socketpair()
    try:
        assert agent._peer_is_owner(left) is True
    finally:
        left.close()
        right.close()


def test_peer_check_allows_when_peercred_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # macOS has no SO_PEERCRED; there the 0700 dir and 0600 socket are the
    # access control, so the check must pass rather than lock everyone out.
    monkeypatch.delattr(socket, "SO_PEERCRED", raising=False)
    left, right = socket.socketpair()
    try:
        assert agent._peer_is_owner(left) is True
    finally:
        left.close()
        right.close()


def test_peer_check_allows_when_the_option_cannot_be_read() -> None:
    left, right = socket.socketpair()
    left.close()
    right.close()
    # getsockopt on a closed socket raises OSError -- treated as "can't tell".
    assert agent._peer_is_owner(left) is True


# --------------------------------------------------------------------------- #
# Request handling (over an in-process socketpair, no daemon)
# --------------------------------------------------------------------------- #
def test_reply_get_found() -> None:
    reply = agent._reply({"op": "get", "label": "dev"}, {"dev": "s3cr3t"})
    assert reply == {"ok": True, "password": "s3cr3t"}


def test_reply_get_missing() -> None:
    reply = agent._reply({"op": "get", "label": "x"}, {})
    assert reply["ok"] is False


def test_reply_list_is_sorted() -> None:
    reply = agent._reply({"op": "list"}, {"b": "1", "a": "2"})
    assert reply == {"ok": True, "labels": ["a", "b"]}


def test_reply_ping() -> None:
    assert agent._reply({"op": "ping"}, {}) == {"ok": True}


def test_reply_unknown_op() -> None:
    assert agent._reply({"op": "nope"}, {})["ok"] is False


def test_handle_answers_get() -> None:
    server_sock, client_sock = socket.socketpair()
    try:
        client_sock.sendall(protocol.encode({"op": "get", "label": "dev"}))
        agent._handle(server_sock, {"dev": "s3cr3t"})
        line = protocol.recv_line(client_sock)
    finally:
        server_sock.close()
        client_sock.close()
    assert json.loads(line) == {"ok": True, "password": "s3cr3t"}


def test_handle_rejects_bad_json() -> None:
    server_sock, client_sock = socket.socketpair()
    try:
        client_sock.sendall(b"not-json\n")
        agent._handle(server_sock, {})
        line = protocol.recv_line(client_sock)
    finally:
        server_sock.close()
        client_sock.close()
    assert json.loads(line)["ok"] is False


def test_handle_rejects_a_foreign_peer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Another user's uid on the far end: refuse before reading the request,
    # and never look at the secrets.
    monkeypatch.setattr(agent, "_peer_is_owner", lambda conn: False)
    server_sock, client_sock = socket.socketpair()
    try:
        client_sock.sendall(protocol.encode({"op": "get", "label": "dev"}))
        agent._handle(server_sock, {"dev": "s3cr3t"})
        line = protocol.recv_line(client_sock)
    finally:
        server_sock.close()
        client_sock.close()
    assert json.loads(line) == {"ok": False, "error": "unauthorized"}


def test_handle_ignores_a_silent_peer() -> None:
    # Peer connects and hangs up without sending anything: no reply, no crash.
    server_sock, client_sock = socket.socketpair()
    client_sock.close()
    try:
        agent._handle(server_sock, {"dev": "s3cr3t"})
    finally:
        server_sock.close()


def test_bind_socket_is_private_and_replaces_stale() -> None:
    paths.runtime_dir(create=True)
    srv = agent._bind_socket()
    try:
        sock_file = paths.socket_path()
        assert sock_file.exists()
        assert os.stat(sock_file).st_mode & 0o777 == 0o600
        # A second bind must clear the stale socket instead of failing.
        srv2 = agent._bind_socket()
        srv2.close()
    finally:
        srv.close()
        agent._remove_runtime_files()


# --------------------------------------------------------------------------- #
# The accept loop and daemon startup
# --------------------------------------------------------------------------- #
def test_shutdown_wipes_runtime_files(catch_process_exit: None) -> None:
    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    paths.socket_path().touch()
    with pytest.raises(ProcessExit) as excinfo:
        agent._shutdown(signal.SIGTERM, None)
    assert excinfo.value.code == 0
    assert not paths.pid_path().exists()
    assert not paths.socket_path().exists()


def test_serve_answers_a_request_then_expires(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
    keep_signal_handlers: None,
    sample_confirmations: list[str],
) -> None:
    clock = FakeClock()
    monkeypatch.setattr(agent, "time", clock)
    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    server_conn, client_conn = socket.socketpair()
    client_conn.sendall(protocol.encode({"op": "get", "label": "dev"}))
    # A transient accept() error, then a real client, then the TTL running out.
    listener = FakeListener(OSError("EINTR"), server_conn, TimeoutError())
    try:
        with pytest.raises(ProcessExit):
            _serve(listener, {"dev": "s3cr3t"}, 0)
        assert json.loads(protocol.recv_line(client_conn)) == {
            "ok": True,
            "password": "s3cr3t",
        }
    finally:
        server_conn.close()
        client_conn.close()
    assert clock.slept == [0.01]  # backed off once, kept serving
    assert not paths.pid_path().exists()
    sample_confirmations.append(
        "ttl expiry confirmed: accept loop wiped socket and pid on shutdown"
    )


def test_serve_shuts_down_once_the_ttl_has_elapsed(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
    keep_signal_handlers: None,
) -> None:
    monkeypatch.setattr(agent, "time", FakeClock(0.0, 100.0))
    listener = FakeListener()
    with pytest.raises(ProcessExit):
        _serve(listener, {"dev": "s3cr3t"}, 60)
    assert listener.timeouts == []  # never armed accept(); expired first


def test_serve_arms_accept_with_the_time_left(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
    keep_signal_handlers: None,
) -> None:
    # start=0 -> deadline 60; loop reads 0.5 (59.5s left), then the accept
    # error lands at 100.0, past the deadline, so it expires instead of looping.
    monkeypatch.setattr(agent, "time", FakeClock(0.0, 0.5, 100.0))
    listener = FakeListener(OSError("EINTR"))
    with pytest.raises(ProcessExit):
        _serve(listener, {"dev": "s3cr3t"}, 60)
    assert listener.timeouts == [59.5]


def test_serve_installs_signal_handlers(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
    keep_signal_handlers: None,
) -> None:
    monkeypatch.setattr(agent, "time", FakeClock())
    with pytest.raises(ProcessExit):
        _serve(FakeListener(TimeoutError()), {}, 0)
    assert signal.getsignal(signal.SIGTERM) is agent._shutdown
    assert signal.getsignal(signal.SIGINT) is agent._shutdown


def test_daemonize_detaches_then_serves(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
) -> None:
    paths.runtime_dir(create=True)
    calls: list[str] = []
    listener, peer = socket.socketpair()

    def fake_serve(
        srv: socket.socket, secrets: Mapping[str, str], ttl: int
    ) -> NoReturn:
        calls.append(f"serve:{sorted(secrets)}:{ttl}")
        raise ProcessExit(0)

    monkeypatch.setattr(os, "setsid", lambda: calls.append("setsid"))
    monkeypatch.setattr(os, "fork", lambda: 0)  # we are the grandchild
    monkeypatch.setattr(agent, "_bind_socket", lambda: listener)
    monkeypatch.setattr(
        os, "dup2", lambda src, dst: calls.append(f"dup2:{dst}")
    )
    monkeypatch.setattr(os, "chdir", lambda path: calls.append(f"chdir:{path}"))
    monkeypatch.setattr(agent, "_serve", fake_serve)
    try:
        with pytest.raises(ProcessExit):
            agent._daemonize_and_serve({"dev": "s3cr3t"}, 60)
    finally:
        listener.close()
        peer.close()
    assert paths.pid_path().read_text() == str(os.getpid())
    assert calls == [
        "setsid",
        "dup2:0",
        "dup2:1",
        "dup2:2",
        "chdir:/",
        "serve:['dev']:60",
    ]


def test_daemonize_intermediate_child_exits(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
) -> None:
    # The middle process of the double fork must exit immediately so the
    # grandchild is reparented to init and never holds the terminal.
    monkeypatch.setattr(os, "setsid", lambda: 0)
    monkeypatch.setattr(os, "fork", lambda: 4242)
    with pytest.raises(ProcessExit) as excinfo:
        agent._daemonize_and_serve({"dev": "s3cr3t"}, 0)
    assert excinfo.value.code == 0
    assert not paths.pid_path().exists()


def test_daemonize_reports_a_bind_failure(
    monkeypatch: pytest.MonkeyPatch,
    catch_process_exit: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def refuse_to_bind() -> socket.socket:
        raise OSError("address already in use")

    monkeypatch.setattr(os, "setsid", lambda: 0)
    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(agent, "_bind_socket", refuse_to_bind)
    with pytest.raises(ProcessExit) as excinfo:
        agent._daemonize_and_serve({"dev": "s3cr3t"}, 0)
    assert excinfo.value.code == 1
    assert "failed to bind" in capsys.readouterr().err


def test_start_daemon_child_becomes_the_daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_daemonize(secrets: Mapping[str, str], ttl: int) -> NoReturn:
        raise ProcessExit(0)

    monkeypatch.setattr(os, "fork", lambda: 0)
    monkeypatch.setattr(agent, "_daemonize_and_serve", fake_daemonize)
    with pytest.raises(ProcessExit):
        agent.start_daemon({"dev": "s3cr3t"}, 0)


def test_start_daemon_parent_reaps_and_reports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reaped: list[int] = []

    def fake_waitpid(pid: int, flags: int) -> tuple[int, int]:
        reaped.append(pid)
        return pid, 0

    monkeypatch.setattr(os, "fork", lambda: 4242)
    monkeypatch.setattr(os, "waitpid", fake_waitpid)
    monkeypatch.setattr(agent, "wait_for_socket", lambda: False)
    assert agent.start_daemon({"dev": "s3cr3t"}, 0) is False
    assert reaped == [4242]


# --------------------------------------------------------------------------- #
# Lifecycle helpers
# --------------------------------------------------------------------------- #
def test_read_pid_and_agent_alive() -> None:
    paths.runtime_dir(create=True)
    assert agent.read_pid() is None
    assert agent.agent_alive() is False
    paths.pid_path().write_text(str(os.getpid()))
    assert agent.read_pid() == os.getpid()
    assert agent.agent_alive() is True


def test_read_pid_ignores_a_corrupt_pid_file() -> None:
    paths.runtime_dir(create=True)
    paths.pid_path().write_text("not-a-pid")
    assert agent.read_pid() is None
    assert agent.agent_alive() is False


def test_agent_alive_false_when_the_process_is_gone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def gone(pid: int, sig: int) -> None:
        raise ProcessLookupError

    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    monkeypatch.setattr(os, "kill", gone)
    assert agent.agent_alive() is False


def test_agent_alive_true_when_the_signal_is_not_permitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The pid got recycled by another user's process: it exists, so treat the
    # agent as alive rather than silently starting a second one.
    def denied(pid: int, sig: int) -> None:
        raise PermissionError

    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    monkeypatch.setattr(os, "kill", denied)
    assert agent.agent_alive() is True


def test_wait_for_socket_gives_up_without_an_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(0.0, 0.0, 1.0)  # start, one poll, then past the deadline
    monkeypatch.setattr(agent, "time", clock)
    assert agent.wait_for_socket(timeout=0.06) is False
    assert clock.slept == [0.05]


def test_stop_when_not_running(
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths.runtime_dir(create=True)
    assert agent._stop() == 0
    assert "not running" in capsys.readouterr().out


def test_stop_signals_a_live_agent_and_wipes_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    signalled: list[tuple[int, int]] = []
    alive = iter([True, False])
    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    paths.socket_path().touch()
    monkeypatch.setattr(agent, "agent_alive", lambda: next(alive, False))
    monkeypatch.setattr(
        os, "kill", lambda pid, sig: signalled.append((pid, sig))
    )
    assert agent._stop() == 0
    assert signalled == [(4242, signal.SIGTERM)]
    assert not paths.pid_path().exists()
    assert not paths.socket_path().exists()
    assert "wiped from memory" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #
def test_cmd_start_caches_identities_and_reports_ttl(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    started: dict[str, object] = {}

    def fake_start_daemon(secrets: Mapping[str, str], ttl: int) -> bool:
        started["secrets"] = dict(secrets)
        started["ttl"] = ttl
        return True

    monkeypatch.setattr(
        agent,
        "prompt_secrets",
        lambda labels, reprompt=False: {"dev": "s3cr3t"},
    )
    monkeypatch.setattr(agent, "start_daemon", fake_start_daemon)
    args = agent._build_parser().parse_args(["start", "dev"])
    assert agent.cmd_start(args) == 0
    assert started == {"secrets": {"dev": "s3cr3t"}, "ttl": 8 * 60 * 60}
    out = capsys.readouterr().out
    assert "1 identity cached: dev" in out
    assert "Auto-expires after 8h" in out


def test_cmd_start_reprimes_and_can_disable_expiry(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No labels on the command line: they come from the Ansible identity list.
    # An agent is already up, so it must be stopped before re-priming.
    stopped: list[bool] = []

    def fake_stop(quiet: bool = False) -> int:
        stopped.append(quiet)
        return 0

    monkeypatch.setenv(
        "ANSIBLE_VAULT_IDENTITY_LIST", "dev@/r/c.py,prod@/r/c.py"
    )
    monkeypatch.setattr(agent, "agent_alive", lambda: bool(not stopped))
    monkeypatch.setattr(agent, "_stop", fake_stop)
    monkeypatch.setattr(
        agent,
        "prompt_secrets",
        lambda labels, reprompt=False: {label: "pw" for label in labels},
    )
    monkeypatch.setattr(agent, "start_daemon", lambda secrets, ttl: True)
    args = agent._build_parser().parse_args(["start", "--ttl", "0"])
    assert agent.cmd_start(args) == 0
    assert stopped == [True]  # quiet restart
    out = capsys.readouterr().out
    assert "2 identities cached: dev, prod" in out
    assert "No auto-expiry" in out


def test_cmd_start_fails_when_the_socket_never_comes_up(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        agent,
        "prompt_secrets",
        lambda labels, reprompt=False: {"dev": "s3cr3t"},
    )
    monkeypatch.setattr(agent, "start_daemon", lambda secrets, ttl: False)
    args = agent._build_parser().parse_args(["start", "dev"])
    assert agent.cmd_start(args) == 1
    assert "failed to start" in capsys.readouterr().err


def test_cmd_status_lists_cached_identities(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_request(
        sock_path: object,
        payload: Mapping[str, object],
        timeout: float = protocol.CONN_TIMEOUT,
    ) -> dict[str, Any]:
        assert payload == {"op": protocol.OP_LIST}
        return {"ok": True, "labels": ["dev", "prod"]}

    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    monkeypatch.setattr(agent, "agent_alive", lambda: True)
    monkeypatch.setattr(protocol, "request", fake_request)
    args = agent._build_parser().parse_args(["status"])
    assert agent.cmd_status(args) == 0
    out = capsys.readouterr().out
    assert "running (pid 4242)" in out
    assert "Cached identities: dev, prod" in out


def test_cmd_status_shows_none_when_nothing_is_cached(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    monkeypatch.setattr(agent, "agent_alive", lambda: True)
    monkeypatch.setattr(
        protocol, "request", lambda sock_path, payload: {"ok": True}
    )
    args = agent._build_parser().parse_args(["status"])
    assert agent.cmd_status(args) == 0
    assert "Cached identities: (none)" in capsys.readouterr().out


def test_cmd_status_reports_an_unreachable_socket(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Pid file says alive but the socket is gone: that is a real failure, so
    # unlike "not running" it exits non-zero.
    def unreachable(
        sock_path: object, payload: Mapping[str, object]
    ) -> dict[str, Any]:
        raise OSError("connection refused")

    paths.runtime_dir(create=True)
    paths.pid_path().write_text("4242")
    monkeypatch.setattr(agent, "agent_alive", lambda: True)
    monkeypatch.setattr(protocol, "request", unreachable)
    args = agent._build_parser().parse_args(["status"])
    assert agent.cmd_status(args) == 1
    assert "socket unreachable" in capsys.readouterr().out


def test_cmd_stop_delegates_to_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    stopped: list[bool] = []

    def fake_stop(quiet: bool = False) -> int:
        stopped.append(quiet)
        return 0

    monkeypatch.setattr(agent, "_stop", fake_stop)
    args = agent._build_parser().parse_args(["stop"])
    assert agent.cmd_stop(args) == 0
    assert stopped == [False]  # the user asked; say what happened


# --------------------------------------------------------------------------- #
# CLI dispatch
# --------------------------------------------------------------------------- #
def test_main_status_not_running(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert agent.main(["status"]) == 0
    assert "not running" in capsys.readouterr().out


def test_main_stop_when_not_running(
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths.runtime_dir(create=True)
    assert agent.main(["stop"]) == 0
    assert "not running" in capsys.readouterr().out


def test_main_without_subcommand_prints_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert agent.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_main_reports_an_interrupted_prompt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Ctrl-C at the password prompt is a normal way out, not a traceback.
    def interrupted(_args: argparse.Namespace) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(agent, "cmd_status", interrupted)
    assert agent.main(["status"]) == 130
    assert "aborted" in capsys.readouterr().err


def test_start_defaults_to_eight_hour_ttl() -> None:
    parser = agent._build_parser()
    assert agent.DEFAULT_TTL_MINUTES == 8 * 60
    assert parser.parse_args(["start"]).ttl == agent.DEFAULT_TTL_MINUTES
    # 0 is a valid explicit value meaning "never expire".
    assert parser.parse_args(["start", "--ttl", "0"]).ttl == 0


def test_format_minutes() -> None:
    assert agent._format_minutes(480) == "8h"
    assert agent._format_minutes(60) == "1h"
    assert agent._format_minutes(90) == "1h 30m"
    assert agent._format_minutes(45) == "45m"


# --------------------------------------------------------------------------- #
# Full end-to-end across a real forked daemon and socket
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(not hasattr(os, "fork"), reason="requires POSIX fork()")
def test_start_daemon_end_to_end(sample_confirmations: list[str]) -> None:
    paths.runtime_dir(create=True)
    started = agent.start_daemon({"dev": "s3cr3t", "prod": "p4ss"}, 0)
    try:
        assert started is True
        assert agent.agent_alive() is True
        password, err = client.from_agent("dev")
        assert password == "s3cr3t"
        assert err == ""
        missing, missing_err = client.from_agent("nope")
        assert missing is None
        assert "no password cached" in missing_err
        reply = protocol.request(paths.socket_path(), {"op": "list"})
        assert reply["labels"] == ["dev", "prod"]
    finally:
        agent._stop(quiet=True)
    assert agent.agent_alive() is False
    sample_confirmations.append(
        "agent lifecycle confirmed: forked daemon served the 'dev' password"
    )
