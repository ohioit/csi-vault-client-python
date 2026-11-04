"""Tests for the dispatch between the agent and client modes."""

import sys

import pytest

from csi_vault_client import agent, cli, client


@pytest.fixture
def agent_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_main(argv: list[str]) -> int:
        calls.append(argv)
        return 11

    monkeypatch.setattr(agent, "main", fake_main)
    return calls


@pytest.fixture
def client_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_main(argv: list[str]) -> int:
        calls.append(argv)
        return 22

    monkeypatch.setattr(client, "main", fake_main)
    return calls


@pytest.mark.parametrize(
    "argv",
    [
        ["start"],
        ["start", "dev", "prod", "--ttl", "60", "--reprompt"],
        ["status"],
        ["stop"],
    ],
)
def test_agent_commands_go_to_the_agent(
    argv: list[str],
    agent_calls: list[list[str]],
    client_calls: list[list[str]],
) -> None:
    assert cli.main(argv) == 11
    assert agent_calls == [argv]
    assert client_calls == []


@pytest.mark.parametrize(
    "argv",
    [
        [],  # Ansible passes no arguments when an identity has no label
        ["--vault-id", "dev"],
        ["--vault-id=dev"],
        ["--vault-id", "start"],  # a label may share a command's name
    ],
)
def test_ansible_invocations_go_to_the_client(
    argv: list[str],
    agent_calls: list[list[str]],
    client_calls: list[list[str]],
) -> None:
    assert cli.main(argv) == 22
    assert client_calls == [argv]
    assert agent_calls == []


def test_arguments_default_to_sys_argv(
    monkeypatch: pytest.MonkeyPatch,
    agent_calls: list[list[str]],
) -> None:
    monkeypatch.setattr(sys, "argv", ["vault-client.pyz", "status"])
    assert cli.main() == 11
    assert agent_calls == [["status"]]


def test_run_exits_with_the_status_of_main(
    monkeypatch: pytest.MonkeyPatch,
    client_calls: list[list[str]],
) -> None:
    monkeypatch.setattr(sys, "argv", ["vault-client.pyz", "--vault-id", "dev"])
    with pytest.raises(SystemExit) as excinfo:
        cli.run()
    assert excinfo.value.code == 22
    assert client_calls == [["--vault-id", "dev"]]


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help_lists_every_mode(
    flag: str,
    capsys: pytest.CaptureFixture[str],
    agent_calls: list[list[str]],
    client_calls: list[list[str]],
) -> None:
    assert cli.main([flag]) == 0
    out = capsys.readouterr().out
    for word in (*cli.AGENT_COMMANDS, "--vault-id"):
        assert word in out
    assert agent_calls == []
    assert client_calls == []


def test_unknown_command_never_reaches_the_client(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sample_confirmations: list[str],
) -> None:
    # A typo must not fall through to the client, which ignores arguments it
    # doesn't know and would print the 'default' password.
    monkeypatch.setenv("VAULT_PW_DEFAULT", "s3cr3t")
    assert cli.main(["stopp"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "s3cr3t" not in captured.err
    assert "unknown command 'stopp'" in captured.err
    sample_confirmations.append(
        "A mistyped command is rejected without printing a password."
    )
