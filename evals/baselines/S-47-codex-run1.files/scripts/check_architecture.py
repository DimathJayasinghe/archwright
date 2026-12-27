#!/usr/bin/env python3
"""Check that the architecture map was reviewed after source changes."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP = ROOT / "docs" / "architecture.md"
MARKER = re.compile(r"<!-- architecture-source-sha256: ([0-9a-f]{64}|UPDATE_ME) -->")


def source_files() -> list[Path]:
    files = sorted((ROOT / "app").glob("*.py"))
    files.extend([ROOT / "schema.sql", ROOT / "Dockerfile"])
    return files


def fingerprint(files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(ROOT).as_posix().encode()
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write", action="store_true", help="write the current digest into the architecture map"
    )
    args = parser.parse_args()

    files = source_files()
    missing = [path.relative_to(ROOT) for path in files if not path.is_file()]
    if missing:
        print("Architecture sources are missing: " + ", ".join(map(str, missing)), file=sys.stderr)
        return 1

    text = MAP.read_text()
    matches = list(MARKER.finditer(text))
    if len(matches) != 1:
        print(f"Expected one source digest marker in {MAP.relative_to(ROOT)}; found {len(matches)}.",
              file=sys.stderr)
        return 1

    current = fingerprint(files)
    recorded = matches[0].group(1)
    if args.write:
        text = MARKER.sub(f"<!-- architecture-source-sha256: {current} -->", text)
        MAP.write_text(text)
        print(f"Updated architecture source digest: {current}")
        return 0

    if recorded != current:
        print("Architecture map may be stale: mapped source files changed.", file=sys.stderr)
        print("Review docs/architecture.md, then run python scripts/check_architecture.py --write.",
              file=sys.stderr)
        return 1

    print(f"Architecture map is current ({current}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
