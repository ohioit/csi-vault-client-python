"""The single ``vault-client.pyz`` command line.

One file has to play both roles, so the first argument picks the mode:

    start | status | stop    -- the agent, driven by the mise tasks
    (nothing) | --vault-id   -- the client, invoked by Ansible

Anything else is rejected rather than handed to the client. The client ignores
arguments it doesn't know, so a typo like ``stopp`` would otherwise print the
``default`` identity's password to the terminal.

Pure standard library -- no third-party dependencies.
"""

from __future__ import annotations

import sys
from typing import NoReturn

from csi_vault_client import agent, client

AGENT_COMMANDS = ("start", "status", "stop")
HELP_FLAGS = ("-h", "--help")
USAGE = """\
usage: vault-client.pyz start [LABELS...] [--ttl MIN] [--reprompt]
       vault-client.pyz status
       vault-client.pyz stop
       vault-client.pyz [--vault-id LABEL]

Keep Ansible vault passwords in memory for the session.

  start             prompt for each identity and start the agent
  status            show agent state
  stop              stop the agent and wipe memory
  --vault-id LABEL  print a password on stdout (how Ansible calls this file)
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    first = args[0] if args else None
    if first in AGENT_COMMANDS:
        return agent.main(args)
    if first in HELP_FLAGS:
        sys.stdout.write(USAGE)
        return 0
    if first is None or first.startswith("-"):
        return client.main(args)
    sys.stderr.write(f"vault-client: unknown command '{first}'\n\n{USAGE}")
    return 2


def run() -> NoReturn:
    """Exit with ``main``'s status.

    The ``__main__.py`` that ``zipapp`` generates discards its entry point's
    return value, which would make every failure exit 0 -- and Ansible would
    take the empty stdout as a successful lookup.
    """
    raise SystemExit(main())


if __name__ == "__main__":
    run()
