#!/usr/bin/env python3
"""Ansible vault-id client script (referenced by path in the identity list).

Named ``*-client.py`` so Ansible treats it as a vault client script and calls
it as ``vault-client.py --vault-id <label>``. Runs with zero install by adding
the sibling ``src`` directory to ``sys.path`` and delegating to the
``csi_vault_client`` package. See the README for how projects wire this up.
"""

import pathlib
import sys


def _main() -> int:
    src = pathlib.Path(__file__).resolve().parent / "src"
    sys.path.insert(0, str(src))
    from csi_vault_client.client import main

    return main(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(_main())
