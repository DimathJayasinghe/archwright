#!/usr/bin/env python3
"""Count structural features in saved eval outputs (a mechanical aid, not a rubric score).

Usage: python3 tools/score_structure.py DIR [DIR ...]
Prints a table per file: text diagram, Mermaid, decision blocks, failure table, code block,
labeled assumptions, arithmetic lines, "verify" flags, and length. Standard library only.
"""
from __future__ import annotations

import glob
import os
import re
import sys

BOX = re.compile(r"[┌└│]|^\s*\+[-+]{6,}\+", re.MULTILINE)


def features(text: str) -> dict:
    text = re.sub(r"<!--.*?-->", "", text, count=1, flags=re.DOTALL)
    return {
        "diag": "Y" if BOX.search(text) else "-",
        "mmd": "Y" if "```mermaid" in text else "-",
        "dec": len(re.findall(r"^\s*D\d+\s{2,}\S", text, re.MULTILINE)),
        "fail": "Y" if re.search(r"failure", text, re.IGNORECASE) and re.search(r"detect|mitigat", text, re.IGNORECASE) else "-",
        "code": "Y" if re.search(r"```(?:python|typescript|ts|go|java|javascript|js|rust|kotlin|ruby|sql)\b", text) else "-",
        "assume": len(set(re.findall(r"\bA\d+\b", text))),
        "math": len(re.findall(r"[=≈]\s*[\d~]|×|\bx\s*\d", text)),
        "verify": len(re.findall(r"verify|checked against|vendor docs", text, re.IGNORECASE)),
        "words": len(text.split()),
    }


def main(argv=None) -> int:
    dirs = argv if argv else ["evals/baselines", "evals/results"]
    print(f"{'file':30} diag mmd dec fail code assume math verify words")
    for directory in dirs:
        for path in sorted(glob.glob(os.path.join(directory, "S-*-run*.md"))):
            with open(path, encoding="utf-8") as handle:
                f = features(handle.read())
            print(f"{directory.rstrip('/').split('/')[-1][:4]}/{os.path.basename(path)[:-3]:25} "
                  f"{f['diag']:>4} {f['mmd']:>3} {f['dec']:>3} {f['fail']:>4} {f['code']:>4} "
                  f"{f['assume']:>6} {f['math']:>4} {f['verify']:>6} {f['words']:>5}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
