#!/usr/bin/env python3
"""Executable entry point for the vault agent.

Referenced by path (e.g. from a mise task) so it runs with zero install: it
adds the sibling ``src`` directory to ``sys.path`` and delegates to the
``csi_vault_client`` package. See the README for how projects wire this up.

When the package is pip-installed instead, use the ``vault-agent`` console
script (see ``[project.scripts]`` in pyproject.toml).
"""

import pathlib
import sys


def _main() -> int:
    src = pathlib.Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(src))
    from csi_vault_client.agent import main

    return main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(_main())
