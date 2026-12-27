#!/usr/bin/env python3
"""Check that the architecture map was reviewed after backend changes."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "docs" / "architecture.md"
MARKER = "<!-- backend-fingerprint:"


def backend_files() -> list[Path]:
    files = sorted((ROOT / "app").glob("*.py"))
    files.extend([ROOT / "schema.sql", ROOT / "Dockerfile"])
    return sorted(path for path in files if path.is_file())


def fingerprint(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        relative = path.relative_to(ROOT).as_posix().encode()
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def main() -> int:
    paths = backend_files()
    current = fingerprint(paths)
    document = MAP.read_text()
    line = f"{MARKER} {current} -->"
    existing = next((item for item in document.splitlines() if item.startswith(MARKER)), None)

    if "--update" in sys.argv[1:]:
        if existing:
            document = document.replace(existing, line, 1)
        else:
            document = line + "\n" + document
        MAP.write_text(document)
        print(f"Updated architecture fingerprint for {len(paths)} backend files.")
        return 0

    if existing != line:
        print("Architecture map is stale or missing its fingerprint.")
        print("Review docs/architecture.md, then run: python scripts/check_architecture.py --update")
        return 1

    print(f"Architecture map is current ({len(paths)} backend files checked).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
