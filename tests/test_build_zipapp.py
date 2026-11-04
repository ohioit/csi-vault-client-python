"""Tests for the script that builds the release artifact."""

import os
import runpy
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

import build_zipapp


def test_build_creates_missing_parent_directories(tmp_path: Path) -> None:
    output = tmp_path / "nested" / "dir" / "vault-client.pyz"
    assert build_zipapp.build(output) == output
    assert output.is_file()


def test_build_packages_only_source_files(tmp_path: Path) -> None:
    output = build_zipapp.build(tmp_path / "vault-client.pyz")
    with zipfile.ZipFile(output) as archive:
        names = set(archive.namelist())
    assert names == {
        "__main__.py",
        "csi_vault_client/__init__.py",
        "csi_vault_client/agent.py",
        "csi_vault_client/cli.py",
        "csi_vault_client/client.py",
        "csi_vault_client/paths.py",
        "csi_vault_client/protocol.py",
    }


def test_rebuilding_changed_metadata_gives_identical_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = build_zipapp.build(tmp_path / "first.pyz")

    source = tmp_path / "checkout"
    shutil.copytree(build_zipapp.SOURCE, source)
    for path in source.rglob("*.py"):
        os.utime(path, (1_000_000_000, 1_000_000_000))
        path.chmod(0o600)
    monkeypatch.setattr(build_zipapp, "SOURCE", source)
    second = build_zipapp.build(tmp_path / "second.pyz")

    assert first.read_bytes() == second.read_bytes()


def test_entries_are_sorted_with_fixed_metadata(tmp_path: Path) -> None:
    output = build_zipapp.build(tmp_path / "vault-client.pyz")
    with zipfile.ZipFile(output) as archive:
        entries = archive.infolist()
    names = [entry.filename for entry in entries]
    assert names == sorted(names)
    for entry in entries:
        assert entry.date_time == build_zipapp.TIMESTAMP
        assert entry.compress_type == zipfile.ZIP_STORED
        assert entry.create_system == build_zipapp.UNIX
        assert entry.external_attr == build_zipapp.FILE_MODE << 16


def test_main_writes_to_the_requested_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "vault-client.pyz"
    assert build_zipapp.main(["--output", str(output)]) == 0
    assert output.is_file()
    assert capsys.readouterr().out.strip() == str(output)


def test_default_output_is_a_client_named_file_in_dist() -> None:
    assert build_zipapp.DEFAULT_OUTPUT.parent.name == "dist"
    assert build_zipapp.DEFAULT_OUTPUT.name == "vault-client.pyz"


def test_script_guard_exits_through_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "vault-client.pyz"
    monkeypatch.setattr(
        sys, "argv", ["build_zipapp.py", "--output", str(output)]
    )
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_path(build_zipapp.__file__, run_name="__main__")
    assert excinfo.value.code == 0
    assert output.is_file()
