"""In-memory Ansible vault-id password agent and client.

``ssh-agent`` for ``ansible-vault``: prime each vault identity once per
session and keep the passwords in memory only, so playbooks decrypt without a
plaintext vault password file on disk or a GUI prompt.

Public entry points live in :mod:`csi_vault_client.agent` (the daemon and its
``start`` / ``status`` / ``stop`` CLI) and :mod:`csi_vault_client.client` (the
Ansible vault-id client script).
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
