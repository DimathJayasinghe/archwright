#!/usr/bin/env python3
"""Compute weighted service-fit scores so totals are arithmetic, not guesses.

Usage:
    python3 score.py [--weights 3,2,2,1.5,0.5,1] [--role NAME] [FILE]

Input (FILE or stdin): one candidate per line, "name: fit ops rel cost lock team", each score 1-5.
Lines that are empty or start with # are ignored. Example:

    Managed PostgreSQL: 5 4 4 4 4 5
    Self-run PostgreSQL on VM: 5 1 2 5 5 4

Prints a table sorted by total (out of 5 x sum of weights), with a fit rating and the arithmetic for
the top row. Weights must sum to 10 so totals are out of 50. Standard library only.
"""
from __future__ import annotations

import argparse
import sys

CRITERIA = ["Fit", "Ops", "Rel", "Cost", "Lock", "Team"]
DEFAULT_WEIGHTS = [3.0, 2.0, 2.0, 1.5, 0.5, 1.0]


def parse_weights(text: str) -> list[float]:
    parts = [float(p) for p in text.split(",")]
    if len(parts) != len(CRITERIA):
        raise ValueError(f"need {len(CRITERIA)} weights, got {len(parts)}")
    if abs(sum(parts) - 10) > 1e-9:
        raise ValueError(f"weights must sum to 10, got {sum(parts):g}")
    return parts


def parse_rows(lines) -> list[tuple[str, list[int]]]:
    rows = []
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValueError(f"line {number}: expected 'name: six scores'")
        name, _, rest = line.rpartition(":")
        scores = [int(x) for x in rest.split()]
        if len(scores) != len(CRITERIA) or not all(1 <= s <= 5 for s in scores):
            raise ValueError(f"line {number}: need six scores from 1 to 5")
        rows.append((name.strip(), scores))
    if not rows:
        raise ValueError("no candidates given")
    return rows


def total(scores: list[int], weights: list[float]) -> float:
    return sum(s * w for s, w in zip(scores, weights))


def rating(value: float) -> str:
    if value >= 40:
        return "strong fit"
    if value >= 30:
        return "acceptable"
    return "poor fit"


def _num(x: float) -> str:
    return f"{x:g}"


def render(rows, weights, role: str = "") -> str:
    ranked = sorted(rows, key=lambda r: total(r[1], weights), reverse=True)
    width = max(9, max(len(n) for n, _ in ranked))
    wtext = ", ".join(f"{c.lower()} {_num(w)}" for c, w in zip(CRITERIA, weights))
    out = [f"Role: {role}   weights: {wtext}" if role else f"weights: {wtext}"]
    out.append(f"{'Candidate':<{width}}  " + " ".join(f"{c:>4}" for c in CRITERIA) + "   Total  Rating")
    for name, scores in ranked:
        t = total(scores, weights)
        out.append(f"{name:<{width}}  " + " ".join(f"{s:>4}" for s in scores) + f"   {t:5.1f}  {rating(t)}")
    name, scores = ranked[0]
    terms = " + ".join(f"{s}x{_num(w)}" for s, w in zip(scores, weights))
    out.append(f"Top: {name} = {terms} = {_num(total(scores, weights))}")
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Weighted service-fit scores.")
    parser.add_argument("file", nargs="?", default="-")
    parser.add_argument("--weights", default=",".join(_num(w) for w in DEFAULT_WEIGHTS))
    parser.add_argument("--role", default="")
    args = parser.parse_args(argv)
    try:
        weights = parse_weights(args.weights)
        if args.file == "-":
            lines = sys.stdin.read().splitlines()
        else:
            with open(args.file, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        rows = parse_rows(lines)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(render(rows, weights, args.role))
    return 0


if __name__ == "__main__":
    sys.exit(main())
