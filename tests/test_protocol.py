"""Tests for the newline-delimited JSON socket protocol."""

import json
import socket
import threading
from pathlib import Path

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


def _serve_once(srv: socket.socket, responder: bytes | None) -> None:
    conn, _ = srv.accept()
    try:
        protocol.recv_line(conn)
        if responder is not None:
            conn.sendall(responder)
    finally:
        conn.close()


def test_request_round_trip(tmp_path: Path) -> None:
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
