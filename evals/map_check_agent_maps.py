#!/usr/bin/env python3
"""How many planted changes does a map that an agent wrote flag?

    python3 evals/map_check_agent_maps.py

The planted project also holds harmless edits, so a stale citation may touch no planted change. One
with no changed line at all would be an error in the check.

For every map saved in `evals/results/S-46*.files` and `S-47*.files`: record it against the project it
was written for, apply the planted changes of `map-stale-small`, mark, and see which changes reach the
reader. No model is called. Line numbers below are those of the unchanged project.
"""
from __future__ import annotations

import difflib
import glob
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "map_check.py")
ORIGINAL = os.path.join(ROOT, "evals", "fixtures", "repair-desk")
PLANTED = os.path.join(ROOT, "evals", "fixtures", "map-stale-small")
MAP = os.path.join("docs", "architecture-map.md")

# What a stale citation must overlap for a reader to learn of the change.
CHANGES = {
    "R1 no email on create": {"app/workorders.py": [(58, 59)]},
    "R2 notifier writes a table": {"app/notify.py": [(9, 11)]},
    "R3 escalation never started": {"app/__init__.py": [(13, 13)]},
    "R4 photos moved to object storage": {"app/attachments.py": [(19, 20), (28, 28)], "app/config.py": [(6, 6)]},
    "R6 webhook calls a chat service": {"app/webhooks.py": [(9, 19)]},
}
NEW_ROUTE = "R5 new billing route"


def overlaps(cite: str, ranges: dict) -> bool:
    path, _, span = cite.rpartition(":")
    first, _, last = span.partition("-")
    return any(int(first) <= high and low <= int(last or first) for low, high in ranges.get(path, []))


def code_changed(cite: str) -> bool:
    """Whether any non-blank line was removed, replaced, or inserted within the cited lines."""
    path, _, span = cite.rpartition(":")
    first, _, last = span.partition("-")
    first, last = int(first), int(last or first)

    def lines(root):
        try:
            with open(os.path.join(root, path), encoding="utf-8") as handle:
                return handle.read().splitlines()
        except FileNotFoundError:
            return None

    before = lines(ORIGINAL)
    after = lines(PLANTED if path.startswith("app/") else ORIGINAL)
    if after is None:
        return True
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal" or not any(line.strip() for line in before[i1:i2] + after[j1:j2]):
            continue
        inside = first <= i1 < last if tag == "insert" else i1 < last and first <= i2
        if inside:
            return True
    return False


def map_in(saved: str):
    """The saved map, wherever the agent put it."""
    found = [os.path.join(folder, name) for folder, _, names in os.walk(saved) for name in names
             if name == os.path.basename(MAP)]
    return sorted(found)[0] if found else None


def evaluate(saved: str):
    """(changes flagged, stale citations, those that touch no planted change, those with no changed line)."""
    with tempfile.TemporaryDirectory(prefix="agent-map-") as repo:
        skip = shutil.ignore_patterns("__pycache__", "CONTRIBUTING.md")
        shutil.copytree(ORIGINAL, repo, dirs_exist_ok=True, ignore=skip)
        os.makedirs(os.path.join(repo, "docs"), exist_ok=True)
        shutil.copy(map_in(saved), os.path.join(repo, MAP))

        def git(*arguments):
            subprocess.run(["git", "-C", repo, *arguments], check=True, capture_output=True)

        def script(command):
            return subprocess.run([sys.executable, "-I", SCRIPT, command, MAP], cwd=repo, text=True,
                                  capture_output=True)

        git("init", "-q")
        git("add", "-A")
        stamped = script("stamp")
        if stamped.returncode != 0:
            return None
        shutil.rmtree(os.path.join(repo, "app"))
        shutil.copytree(PLANTED, repo, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "docs"))
        git("add", "-A")
        report = script("mark").stdout.splitlines()
    stale = [line.split()[-1] for line in report if line.startswith("  stale ")]
    flagged = [name for name, ranges in CHANGES.items() if any(overlaps(cite, ranges) for cite in stale)]
    if any(line.startswith("  new file ") and line.endswith("app/billing.py") for line in report):
        flagged.append(NEW_ROUTE)
    other = [cite for cite in stale if not any(overlaps(cite, ranges) for ranges in CHANGES.values())]
    return flagged, stale, other, [cite for cite in other if not code_changed(cite)]


def main() -> int:
    every = sorted(list(CHANGES) + [NEW_ROUTE])
    print("| Map | Planted changes flagged, of 6 | Missed | Stale citations | No planted change |"
          " Of those, no changed line |")
    print("| - | - | - | - | - | - |")
    for saved in sorted(glob.glob(os.path.join(ROOT, "evals", "results", "S-4[67]-*.files"))):
        name = os.path.basename(saved)[: -len(".files")]
        if map_in(saved) is None:
            print(f"| `{name}` | no file named {os.path.basename(MAP)} | | | | |")
            continue
        result = evaluate(saved)
        if result is None:
            print(f"| `{name}` | not recorded | | | | |")
            continue
        flagged, stale, other, unchanged = result
        missed = ", ".join(change.split()[0] for change in every if change not in flagged) or "none"
        print(f"| `{name}` | {len(flagged)} | {missed} | {len(stale)} | {len(other)} | {len(unchanged)} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
