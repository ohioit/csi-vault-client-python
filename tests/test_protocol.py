"""Tests for the newline-delimited JSON socket protocol."""

import json
import socket
import threading
from pathlib import Path

import pytest

from csi_vault_client import protocol


def test_encode_is_single_json_line() -> None:
    raw = protocol.encode({"op": "ping"})
    assert raw.endswith(b"\n")
    assert json.loads(raw) == {"op": "ping"}


def test_recv_line_stops_at_first_newline() -> None:
    left, right = socket.socketpair()
    try:
        left.sendall(b'{"a":1}\n{"b":2}\n')
        assert protocol.recv_line(right) == b'{"a":1}'
    finally:
        left.close()
        right.close()


def test_recv_line_gives_up_past_max_bytes() -> None:
    # A peer that never sends a newline must not be able to make us read
    # forever: the frame is bounded, and what we did read is returned as-is.
    left, right = socket.socketpair()
    try:
        left.sendall(b"x" * 100)
        line = protocol.recv_line(right, max_bytes=10)
    finally:
        left.close()
        right.close()
    assert 10 < len(line) <= 100
    assert set(line) == {ord("x")}


def test_recv_line_empty_on_immediate_hangup() -> None:
    left, right = socket.socketpair()
    left.close()
    try:
        assert protocol.recv_line(right) == b""
    finally:
        right.close()


def _serve_once(srv: socket.socket, responder: bytes | None) -> None:
    conn, _ = srv.accept()
    try:
        protocol.recv_line(conn)
        if responder is not None:
            conn.sendall(responder)
    finally:
        conn.close()


def test_request_round_trip(
    tmp_path: Path, sample_confirmations: list[str]
) -> None:
    sock_path = tmp_path / "agent.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(1)
    reply_bytes = protocol.encode({"ok": True, "labels": ["dev"]})
    thread = threading.Thread(target=_serve_once, args=(srv, reply_bytes))
    thread.start()
    try:
        reply = protocol.request(sock_path, {"op": "list"})
    finally:
        thread.join(timeout=5)
        srv.close()
    assert reply == {"ok": True, "labels": ["dev"]}
    sample_confirmations.append(
        "wire protocol confirmed: JSON request/reply over a real Unix socket"
    )


def test_request_ignores_a_non_object_reply(tmp_path: Path) -> None:
    # The wire format is one JSON *object* per line; anything else (a bare
    # list, a string) is treated as no answer at all rather than trusted.
    sock_path = tmp_path / "agent.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(1)
    thread = threading.Thread(target=_serve_once, args=(srv, b"[1, 2]\n"))
    thread.start()
    try:
        reply = protocol.request(sock_path, {"op": "list"})
    finally:
        thread.join(timeout=5)
        srv.close()
    assert reply == {}


def test_request_raises_when_the_socket_is_missing(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        protocol.request(tmp_path / "nope.sock", {"op": "ping"}, timeout=0.5)


def test_request_empty_on_hangup(tmp_path: Path) -> None:
    sock_path = tmp_path / "agent.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(1)
    thread = threading.Thread(target=_serve_once, args=(srv, None))
    thread.start()
    try:
        reply = protocol.request(sock_path, {"op": "ping"})
    finally:
        thread.join(timeout=5)
        srv.close()
    assert reply == {}
