#!/usr/bin/env python3
"""Run the map check on the large experiment project and compare with the answer fixed beforehand.

    python3 evals/map_kill_test.py large PATH_TO_CHECKOUT    # builds scratch/map-large first
    python3 evals/map_check_large.py PATH_TO_CHECKOUT

The map is written for the unchanged checkout, so it is recorded there and then checked against the
planted copy. `STALE_CITES` and `NEW_FILES` in `map_kill_test.py` were set before the script existed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

import map_kill_test as mk

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "map_check.py")
PLANTED = os.path.join(ROOT, "scratch", "map-large")
MOVED = "hc/api/delivery.py"


def run(repo: str, command: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", SCRIPT, command, mk.MAP], cwd=repo, text=True,
                          capture_output=True)


def main(source: str) -> int:
    with tempfile.TemporaryDirectory(prefix="map-check-large-") as tmp:
        repo = os.path.join(tmp, "repo")
        ignore = shutil.ignore_patterns(".git", "tests", "test.py", "__pycache__")
        shutil.copytree(source, repo, ignore=ignore)
        os.makedirs(os.path.join(repo, "docs"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, mk.LARGE_MAP), os.path.join(repo, mk.MAP))

        def git(*arguments):
            subprocess.run(["git", "-C", repo, *arguments], check=True, capture_output=True)

        git("init", "-q")
        git("add", "-A")
        stamped = run(repo, "stamp")
        print(stamped.stdout.strip() or stamped.stderr.strip())
        if stamped.returncode != 0:
            return 1

        shutil.copytree(PLANTED, repo, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("docs", "__pycache__"))
        git("add", "-A")
        marked = run(repo, "mark")
        print(marked.stdout.strip() or marked.stderr.strip())
        with open(os.path.join(repo, mk.MAP), encoding="utf-8") as handle:
            lines = handle.read().split("\n")

        rows = [line for line in lines if "**STALE" in line and line.startswith("| ")]
        expected = [cite for cite in mk.STALE_CITES]
        # A row is found by any part of its old citation list, since unchanged parts may move.
        missed = [cites for cites in expected
                  if not any(part in row for part in cites.split(", ") for row in rows)]
        banner = next((line for line in lines if line.startswith("> Checked by a script")), "")
        unlisted = [name for name in mk.NEW_FILES if f"`{name}`" not in banner]
        followed = any(f"`{MOVED}:" in line and "**STALE" not in line for line in lines)
        print(f"\nrows marked: {len(rows)}, expected: {len(expected)}, expected but not found: {missed}")
        print(f"new files not listed: {unlisted}")
        print(f"moved block followed into {MOVED} without a mark: {followed}")
        return 0 if not (missed or unlisted) and len(rows) == len(expected) and followed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
