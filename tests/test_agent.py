"""Tests for the in-memory vault agent: parsing, protocol, and lifecycle.

The autouse ``isolated_runtime_dir`` fixture keeps every test on a private,
throwaway socket directory, so nothing here can touch a real running agent.
"""

import getpass
import json
import os
import socket
from collections.abc import Iterator

import pytest

from csi_vault_client import agent, client, paths, protocol


# --------------------------------------------------------------------------- #
# Identity list parsing
# --------------------------------------------------------------------------- #
def test_parse_labels_takes_label_before_at_and_dedupes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "ANSIBLE_VAULT_IDENTITY_LIST",
        "dev@/r/vault-client.py, prod@/r/vault-client.py, dev@/r/x.py",
    )
    assert agent.parse_labels() == ["dev", "prod"]


def test_parse_labels_plain_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANSIBLE_VAULT_IDENTITY_LIST", "solo")
    assert agent.parse_labels() == ["solo"]


def test_parse_labels_missing_env_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANSIBLE_VAULT_IDENTITY_LIST", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        agent.parse_labels()
    assert excinfo.value.code == 2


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
# Lifecycle helpers
# --------------------------------------------------------------------------- #
def test_read_pid_and_agent_alive() -> None:
    paths.runtime_dir(create=True)
    assert agent.read_pid() is None
    assert agent.agent_alive() is False
    paths.pid_path().write_text(str(os.getpid()))
    assert agent.read_pid() == os.getpid()
    assert agent.agent_alive() is True


def test_stop_when_not_running(
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths.runtime_dir(create=True)
    assert agent._stop() == 0
    assert "not running" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# CLI dispatch
# --------------------------------------------------------------------------- #
def test_main_status_not_running(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert agent.main(["status"]) == 0
    assert "not running" in capsys.readouterr().out


def test_main_without_subcommand_prints_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert agent.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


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
def test_start_daemon_end_to_end() -> None:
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
