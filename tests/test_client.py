"""Tests for vault-id password resolution in the client.

The autouse ``isolated_runtime_dir`` fixture guarantees no agent socket exists,
so agent lookups fail cleanly unless a test starts one.
"""

import pytest

from csi_vault_client import client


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


def test_resolve_prefers_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "from-env")
    password, err = client.resolve("dev")
    assert password == "from-env"
    assert err == ""


def test_main_writes_password_without_newline(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "s3cr3t")
    rc = client.main(["--vault-id", "dev"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "s3cr3t"  # verbatim, no trailing newline


def test_main_fails_loudly_when_unresolved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("VAULT_PW_DEV", raising=False)
    rc = client.main(["--vault-id", "dev"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "Run `mise run vault`" in captured.err
