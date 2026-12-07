"""Ansible vault-id client resolution.

Ansible runs the client script once per vault identity as
``vault-client.pyz --vault-id <label>`` and uses stdout as that identity's
password. (Ansible treats any executable whose name ends in ``-client``, before
any extension, as a vault client script.)

The password is resolved without ever touching disk:

    1. ``$VAULT_PW_<LABEL>``   -- escape hatch for CI / one-off overrides
    2. the running in-memory vault agent, over its socket

If neither works we exit non-zero with a hint, so Ansible fails loudly instead
of prompting mid-run.

Pure standard library -- no third-party dependencies.
"""

from __future__ import annotations

import argparse
import os
import sys

from csi_vault_client import protocol
from csi_vault_client.paths import socket_path


def env_override(label: str) -> str | None:
    """Return the ``$VAULT_PW_<LABEL>`` override for ``label`` if set.

    The label is upper-cased and every non-alphanumeric character becomes an
    underscore, so ``prod-db`` maps to ``$VAULT_PW_PROD_DB``.
    """
    suffix = "".join(c if c.isalnum() else "_" for c in label).upper()
    return os.environ.get(f"VAULT_PW_{suffix}")


def from_agent(label: str) -> tuple[str | None, str]:
    """Fetch ``label`` from the agent. Returns ``(password, error)``."""
    sock = socket_path()
    if not sock.exists():
        return None, "no vault agent is running"
    try:
        reply = protocol.request(sock, {"op": protocol.OP_GET, "label": label})
    except OSError as exc:
        return None, f"could not reach vault agent ({exc})"
    if reply.get("ok"):
        password = reply.get("password")
        if isinstance(password, str):
            return password, ""
        return None, "malformed reply from vault agent"
    return None, str(reply.get("error", "unknown error"))


def resolve(label: str) -> tuple[str | None, str]:
    """Resolve a password for ``label``: env override first, then the agent."""
    override = env_override(label)
    if override is not None:
        return override, ""
    return from_agent(label)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--vault-id", default=os.environ.get("VAULT_ID", "default")
    )
    args, _ = parser.parse_known_args(argv)
    label: str = args.vault_id

    password, err = resolve(label)
    if password is not None:
        sys.stdout.write(password)  # no trailing newline; used verbatim
        return 0

    sys.stderr.write(
        f"vault-client: {err} for vault-id '{label}'.\n"
        "  Run `mise run vault` first to enter and cache your vault "
        "passwords.\n"
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
