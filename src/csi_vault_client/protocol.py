"""Newline-delimited JSON protocol spoken over the agent's socket.

Both the daemon and its clients use these helpers, so the wire format has a
single definition. Each message is one JSON object on its own line.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Mapping
from pathlib import Path
from typing import Any

OP_GET = "get"
OP_LIST = "list"
OP_PING = "ping"

CONN_TIMEOUT = 5.0
MAX_LINE = 64 * 1024
RECV_CHUNK = 4096


def encode(payload: Mapping[str, object]) -> bytes:
    """Serialize one message as a single newline-terminated JSON line."""
    return (json.dumps(payload) + "\n").encode()


def recv_line(conn: socket.socket, max_bytes: int = MAX_LINE) -> bytes:
    """Read one newline-delimited frame, bounded by ``max_bytes``."""
    buf = b""
    while b"\n" not in buf:
        chunk = conn.recv(RECV_CHUNK)
        if not chunk:
            break
        buf += chunk
        if len(buf) > max_bytes:
            break
    return buf.split(b"\n", 1)[0]


def request(
    sock_path: Path,
    payload: Mapping[str, object],
    timeout: float = CONN_TIMEOUT,
) -> dict[str, Any]:
    """Send one request to the agent and return its parsed JSON reply.

    Raises ``OSError`` if the socket cannot be reached. Returns an empty dict
    if the agent closes the connection without replying.
    """
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(sock_path))
        sock.sendall(encode(payload))
        line = recv_line(sock)
    finally:
        sock.close()
    if not line:
        return {}
    data = json.loads(line.decode())
    return data if isinstance(data, dict) else {}
