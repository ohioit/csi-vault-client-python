"""Tests for vault-id password resolution in the client.

The autouse ``isolated_runtime_dir`` fixture guarantees no agent socket exists,
so agent lookups fail cleanly unless a test starts one.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from csi_vault_client import client, paths, protocol


def test_env_override_sanitizes_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAULT_PW_PROD_DB", "hunter2")
    assert client.env_override("prod-db") == "hunter2"


def test_env_override_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VAULT_PW_DEV", raising=False)
    assert client.env_override("dev") is None


def test_from_agent_without_socket() -> None:
    password, err = client.from_agent("dev")
    assert password is None
    assert "no vault agent" in err


def test_from_agent_reports_an_unreachable_socket() -> None:
    # A leftover socket file with nothing listening behind it: connect() fails,
    # and the client must say so instead of blowing up mid-playbook.
    paths.runtime_dir(create=True)
    paths.socket_path().touch()
    password, err = client.from_agent("dev")
    assert password is None
    assert "could not reach vault agent" in err


def test_from_agent_rejects_a_malformed_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths.runtime_dir(create=True)
    paths.socket_path().touch()

    def fake_request(
        sock_path: Path,
        payload: Mapping[str, object],
        timeout: float = protocol.CONN_TIMEOUT,
    ) -> dict[str, Any]:
        return {"ok": True, "password": 1234}  # not a string

    monkeypatch.setattr(protocol, "request", fake_request)
    password, err = client.from_agent("dev")
    assert password is None
    assert "malformed reply" in err


def test_from_agent_relays_the_agent_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths.runtime_dir(create=True)
    paths.socket_path().touch()

    def fake_request(
        sock_path: Path,
        payload: Mapping[str, object],
        timeout: float = protocol.CONN_TIMEOUT,
    ) -> dict[str, Any]:
        return {"ok": False, "error": "no password cached for vault-id 'dev'"}

    monkeypatch.setattr(protocol, "request", fake_request)
    password, err = client.from_agent("dev")
    assert password is None
    assert err == "no password cached for vault-id 'dev'"


def test_resolve_prefers_env_override(
    monkeypatch: pytest.MonkeyPatch,
    sample_confirmations: list[str],
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "from-env")
    password, err = client.resolve("dev")
    assert password == "from-env"
    assert err == ""
    sample_confirmations.append(
        "resolution precedence confirmed: $VAULT_PW_DEV overrides the agent"
    )


def test_resolve_falls_through_to_the_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("VAULT_PW_DEV", raising=False)
    password, err = client.resolve("dev")
    assert password is None
    assert "no vault agent" in err


def test_main_writes_password_without_newline(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "s3cr3t")
    rc = client.main(["--vault-id", "dev"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "s3cr3t"  # verbatim, no trailing newline


def test_main_defaults_the_label_to_vault_id_env(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Ansible passes --vault-id, but a bare invocation must still resolve the
    # identity named by $VAULT_ID (and "default" when even that is unset).
    monkeypatch.setenv("VAULT_ID", "prod")
    monkeypatch.setenv("VAULT_PW_PROD", "p4ss")
    assert client.main([]) == 0
    assert capsys.readouterr().out == "p4ss"


def test_main_ignores_unknown_arguments(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Ansible has added flags to vault client scripts before; unknown ones must
    # not turn into a hard argparse failure mid-playbook.
    monkeypatch.setenv("VAULT_PW_DEV", "s3cr3t")
    assert client.main(["--vault-id", "dev", "--some-future-flag"]) == 0
    assert capsys.readouterr().out == "s3cr3t"


def test_main_fails_loudly_when_unresolved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("VAULT_PW_DEV", raising=False)
    rc = client.main(["--vault-id", "dev"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "Run `mise run vault`" in captured.err
