"""Tests that the files release-please maintains stay in step.

Release-please only rewrites what ``release-please-config.json`` lists, so a
moved file or a lost annotation would leave a version behind without any error.
"""

import json
import tomllib
from pathlib import Path

import csi_vault_client

REPO_ROOT = Path(__file__).resolve().parent.parent


def manifest_version() -> str:
    manifest = json.loads(
        (REPO_ROOT / ".release-please-manifest.json").read_text()
    )
    return str(manifest["."])


def test_pyproject_matches_the_manifest() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == manifest_version()


def test_uv_lock_matches_the_manifest() -> None:
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text())
    versions = [
        package["version"]
        for package in lock["package"]
        if package["name"] == "csi-vault-client"
    ]
    assert versions == [manifest_version()]


def test_package_version_matches_the_manifest() -> None:
    assert csi_vault_client.__version__ == manifest_version()


def test_every_extra_file_exists() -> None:
    config = json.loads((REPO_ROOT / "release-please-config.json").read_text())
    for entry in config["packages"]["."]["extra-files"]:
        assert (REPO_ROOT / entry["path"]).is_file(), entry["path"]


def test_package_version_line_keeps_its_annotation() -> None:
    # Without this comment release-please's generic updater skips the line.
    init = Path(csi_vault_client.__file__).read_text()
    assert f'"{manifest_version()}"  # x-release-please-version' in init
