#!/usr/bin/env python3
"""Lint every saved eval output with the depth and mode its scenario calls for.

Usage: python3 tools/lint_results.py [DIR ...]      (default: evals/results)
Prints one line per file: finding count and the finding codes. Dev tool, standard library only.
"""
from __future__ import annotations

import collections
import glob
import re
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "archwright", "scripts"))
import lint_output  # noqa: E402

SHAPES = {
    "S-01": ("standard", "greenfield"),
    "S-05": ("standard", "scaleup"),
    "S-09": ("quick", "greenfield"),
    "S-10": ("standard", "greenfield"),
    "S-11": ("standard", "greenfield"),
    "S-13": ("standard", "greenfield"),
    "S-02": ("standard", "greenfield"),
    "S-06": ("standard", "greenfield"),
    "S-14": ("standard", "review"),
    "S-15": ("standard", "explain"),
    "S-16": ("standard", "cost"),
    "S-17": ("standard", "decide"),
    "S-18": ("standard", "greenfield"),
    "S-19": ("standard", "greenfield"),
    "S-20": ("standard", "production"),
    "S-21": ("standard", "feature"),
    "S-22": ("standard", "production"),
    "S-23": ("standard", "decide"),
    "S-24": ("standard", "scaleup"),
    "S-25": ("standard", "scaleup"),
    "S-26": ("standard", "greenfield"),
    "S-27": ("standard", "greenfield"),
    "S-28": ("standard", "greenfield"),
    "S-29": ("standard", "greenfield"),
    "S-30": ("standard", "greenfield"),
    "S-31": ("standard", "greenfield"),
    "S-32": ("standard", "greenfield"),
    "S-33": ("standard", "feature"),
    "S-34": ("standard", "scaleup"),
    "S-35": ("standard", "greenfield"),
}


def scenario_shape(scenario: str) -> tuple[str, str]:
    """Read Depth/Mode metadata from the scenario file, falling back to the table."""
    path = os.path.join(ROOT, "evals", "scenarios", f"{scenario}.md")
    depth = mode = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        depth_match = re.search(r"^Depth:\s*(\S+)\s*$", text, re.MULTILINE)
        mode_match = re.search(r"^Mode:\s*(\S+)\s*$", text, re.MULTILINE)
        if depth_match and mode_match:
            depth, mode = depth_match.group(1), mode_match.group(1)
    if depth and mode:
        return depth, mode
    return SHAPES.get(scenario, ("standard", "greenfield"))


def scenario_id(filename: str) -> str:
    """Return the scenario id (for example S-09) from a result file name."""
    match = re.match(r"(S-\d+)-", filename)
    return match.group(1) if match else filename


def main(argv=None) -> int:
    dirs = (argv if argv else [os.path.join(ROOT, "evals", "results")])
    total = 0
    for directory in dirs:
        for path in sorted(glob.glob(os.path.join(directory, "S-*-run*.md"))):
            name = os.path.basename(path)
            scenario = scenario_id(name)
            depth, mode = scenario_shape(scenario)
            with open(path, encoding="utf-8") as handle:
                findings = lint_output.lint(handle.read(), depth, 100, mode)
            counts = collections.Counter(f.code for f in findings)
            total += len(findings)
            summary = ", ".join(f"{code} x{n}" for code, n in sorted(counts.items())) or "clean"
            print(f"{name:28} {depth:8} {mode:10} {len(findings):3}  {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
