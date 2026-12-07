"""Tests for the executable entry points.

The ``python -m`` guards inside the package, and the console script an
installed copy exposes. The zipapp has its own suite in ``test_zipapp.py``.
"""

import runpy
import sys
import tomllib
from pathlib import Path

import pytest

from csi_vault_client import cli

REPO_ROOT = Path(__file__).resolve().parent.parent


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


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_cli_module_guard_exits_through_main(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["vault-client", "status"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("csi_vault_client.cli", run_name="__main__")
    assert excinfo.value.code == 0
    assert "not running" in capsys.readouterr().out


def test_console_script_points_at_the_cli() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    scripts = pyproject["project"]["scripts"]
    assert scripts == {"vault-client": "csi_vault_client.cli:main"}
    assert callable(cli.main)
