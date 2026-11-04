#!/usr/bin/env python3
"""Build the single-file ``vault-client.pyz`` that releases ship.

The name matters: Ansible only passes ``--vault-id`` to an executable whose
name ends in ``-client`` before any extension.

The same source always builds the same bytes, whichever Python runs this, so a
release can be checked by rebuilding its tag. That rules out ``zipapp`` itself,
which records timestamps. Entries are also left uncompressed, because compressed
output varies with the zlib a Python was built against.
"""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "src"
DEFAULT_OUTPUT = REPO_ROOT / "dist" / "vault-client.pyz"
SHEBANG = b"#!/usr/bin/env python3\n"
MAIN = b"from csi_vault_client.cli import run\n\nrun()\n"
TIMESTAMP = (1980, 1, 1, 0, 0, 0)  # the earliest a zip file can record
FILE_MODE = 0o644
UNIX = 3


def _entries() -> dict[str, bytes]:
    """Map each archive path to its content: ``.py`` files only."""
    entries = {
        path.relative_to(SOURCE).as_posix(): path.read_bytes()
        for path in SOURCE.rglob("*.py")
    }
    entries["__main__.py"] = MAIN
    return entries


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    """Write the executable zipapp to ``output`` and return its path."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as file:
        file.write(SHEBANG)
        with zipfile.ZipFile(file, "w") as archive:
            for name, content in sorted(_entries().items()):
                entry = zipfile.ZipInfo(name, TIMESTAMP)
                entry.create_system = UNIX
                entry.external_attr = FILE_MODE << 16
                archive.writestr(entry, content)
    output.chmod(0o755)
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    print(build(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
