"""Tests for the executable entry points.

Two ways in have to keep working: the installed console scripts
(``vault-agent`` / ``vault-client``, which land on the ``main`` guards inside
the package) and the zero-install launchers at the repo root that Ansible and
the mise tasks reference by path.
"""

import runpy
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def restore_sys_path() -> Iterator[None]:
    """Undo the ``sys.path`` insert the root launchers do on import."""
    saved = list(sys.path)
    try:
        yield
    finally:
        sys.path[:] = saved


# runpy re-executes a module the rest of the suite has already imported, which
# is exactly the point here -- ignore its "found in sys.modules" warning.
@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_agent_module_guard_exits_through_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["vault-agent", "status"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("csi_vault_client.agent", run_name="__main__")
    assert excinfo.value.code == 0
    assert "not running" in capsys.readouterr().out


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_client_module_guard_exits_through_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "s3cr3t")
    monkeypatch.setattr(sys, "argv", ["vault-client", "--vault-id", "dev"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("csi_vault_client.client", run_name="__main__")
    assert excinfo.value.code == 0
    assert capsys.readouterr().out == "s3cr3t"


def test_root_agent_launcher_delegates_to_the_package(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The zero-install path: run the script by path with no package installed
    # on sys.path and let it bootstrap `src` itself.
    monkeypatch.setattr(sys, "argv", ["vault-agent.py", "status"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_path(str(REPO_ROOT / "vault-agent.py"), run_name="__main__")
    assert excinfo.value.code == 0
    assert "not running" in capsys.readouterr().out


def test_root_client_launcher_delegates_to_the_package(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VAULT_PW_DEV", "s3cr3t")
    monkeypatch.setattr(sys, "argv", ["vault-client.py", "--vault-id", "dev"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_path(str(REPO_ROOT / "vault-client.py"), run_name="__main__")
    assert excinfo.value.code == 0
    assert capsys.readouterr().out == "s3cr3t"
