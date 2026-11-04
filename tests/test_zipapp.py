"""End-to-end tests against the built ``vault-client.pyz``.

These run the real artifact as a separate process, the way mise and Ansible do.
Set ``$ZIPAPP_TEST_PYTHON`` to run them under another interpreter; CI uses that
to cover every Python the README promises.
"""

import os
import select
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

import build_zipapp

pty = pytest.importorskip("pty")  # absent without fork(), as on Windows

PYTHON = os.environ.get("ZIPAPP_TEST_PYTHON", sys.executable)
PTY_TIMEOUT = 10.0


@pytest.fixture(scope="session")
def pyz(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_zipapp.build(
        tmp_path_factory.mktemp("build") / build_zipapp.DEFAULT_OUTPUT.name
    )


@pytest.fixture
def stop_agent(pyz: Path) -> Iterator[None]:
    """Never leave a daemon behind, even when a test fails midway."""
    try:
        yield
    finally:
        run(pyz, "stop")


def run(pyz: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, str(pyz), *args],
        capture_output=True,
        text=True,
        timeout=PTY_TIMEOUT,
        check=False,
    )


def read_until(fd: int, marker: bytes | None) -> bytes:
    """Read a pty until ``marker`` appears, or until EOF if it is ``None``."""
    seen = b""
    deadline = time.monotonic() + PTY_TIMEOUT
    while time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.1)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:  # Linux reports a closed pty as EIO
            chunk = b""
        if not chunk:
            assert marker is None, f"EOF before {marker!r}: {seen!r}"
            return seen
        seen += chunk
        if marker is not None and marker in seen:
            return seen
    pytest.fail(f"timed out waiting for {marker!r}: {seen!r}")


def prime(cwd: Path, script: str, *labels: str) -> str:
    """Run ``start`` on a real pty, typing a password for each label."""
    argv = [PYTHON, script, "start", *labels, "--ttl", "5"]
    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover
        os.chdir(cwd)
        os.execv(PYTHON, argv)  # noqa: S606
    try:
        for label in labels:
            read_until(fd, f"password for '{label}'".encode())
            os.write(fd, f"pw-{label}\n".encode())
        output = read_until(fd, None).decode()
    finally:
        os.close(fd)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 0, output
    return output


def test_artifact_name_satisfies_ansibles_client_script_rule(
    pyz: Path,
) -> None:
    # Mirrors ansible.parsing.vault.script_is_client. Without this Ansible
    # would not pass --vault-id, and every identity would get the same answer.
    stem, _ = os.path.splitext(pyz.name)
    assert stem.endswith("-client")


def test_build_is_byte_identical_under_this_interpreter(
    pyz: Path,
    tmp_path: Path,
) -> None:
    output = tmp_path / pyz.name
    subprocess.run(
        [PYTHON, build_zipapp.__file__, "--output", str(output)],
        capture_output=True,
        timeout=PTY_TIMEOUT,
        check=True,
    )
    assert output.read_bytes() == pyz.read_bytes()


def test_artifact_runs_directly_through_its_shebang(pyz: Path) -> None:
    assert pyz.read_bytes().startswith(b"#!/usr/bin/env python3\n")
    result = subprocess.run(
        [str(pyz), "status"],
        capture_output=True,
        text=True,
        timeout=PTY_TIMEOUT,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "not running" in result.stdout


def test_client_prints_the_override_with_no_trailing_newline(
    pyz: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VAULT_PW_PROD_DB", "s3cr3t")
    result = run(pyz, "--vault-id", "prod-db")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "s3cr3t"


def test_client_fails_loudly_without_an_agent(pyz: Path) -> None:
    result = run(pyz, "--vault-id", "dev")
    assert result.returncode == 1
    assert result.stdout == ""
    assert "mise run vault" in result.stderr


def test_unknown_command_is_rejected(pyz: Path) -> None:
    result = run(pyz, "stopp")
    assert result.returncode == 2
    assert result.stdout == ""


@pytest.mark.usefixtures("stop_agent")
def test_full_lifecycle_from_the_artifact(
    pyz: Path,
    sample_confirmations: list[str],
) -> None:
    # A relative path on purpose: the daemon chdirs to "/", which would break
    # any import it still had to do from a relative zipapp path.
    output = prime(pyz.parent, pyz.name, "dev", "prod")
    assert "2 identities cached" in output

    status = run(pyz, "status")
    assert "running" in status.stdout
    assert "dev, prod" in status.stdout

    assert run(pyz, "--vault-id", "dev").stdout == "pw-dev"
    assert run(pyz, "--vault-id", "prod").stdout == "pw-prod"

    missing = run(pyz, "--vault-id", "other")
    assert missing.returncode == 1
    assert "no password cached" in missing.stderr

    assert "wiped" in run(pyz, "stop").stdout
    assert "not running" in run(pyz, "status").stdout
    assert run(pyz, "--vault-id", "dev").returncode == 1
    sample_confirmations.append(
        "The zipapp primes, serves and wipes passwords through a real daemon."
    )
