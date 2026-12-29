#!/usr/bin/env python3
"""Pack runpls into dist/runpls.pyz, a single file that needs nothing but Python."""

from __future__ import annotations

import shutil
import sys
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "dist" / "runpls.pyz"

# Python older than 3.9 cannot even parse the package, so tell before importing it.
MAIN = """\
import sys

if sys.version_info < (3, 9):
    sys.exit("runpls needs Python 3.9 or newer, and this is %d.%d" % sys.version_info[:2])

from runpls.cli import main

sys.exit(main())
"""


def build(target: Path = TARGET) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        ignored = shutil.ignore_patterns("__pycache__", "py.typed")
        shutil.copytree(ROOT / "runpls", Path(folder, "runpls"), ignore=ignored)
        Path(folder, "__main__.py").write_text(MAIN, encoding="utf-8")
        zipapp.create_archive(folder, target, "/usr/bin/env python3", compressed=True)
    target.chmod(0o755)
    return target


if __name__ == "__main__":
    built = build(Path(sys.argv[1]) if len(sys.argv) > 1 else TARGET)
    print(f"{built} ({built.stat().st_size // 1024} KB)")
