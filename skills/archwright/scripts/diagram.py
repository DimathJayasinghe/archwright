#!/usr/bin/env python3
"""Draw aligned text boxes so right borders never drift.

Usage:
    python3 diagram.py stack [--ascii] [--max-width N] [FILE]

Reads FILE (or stdin when FILE is omitted or "-"). Each input line is one of:
    Title | detail | detail     a box; the first part is the title, the rest are detail lines
    -> label                    an arrow with a label, drawn between the boxes above and below
Blank lines are ignored. Boxes share one width and one center column, so borders always align.
Prints the diagram; wrap it in a fenced code block in the answer. Exits 2 on bad input.
Standard library only.
"""
from __future__ import annotations

import argparse
import sys

UNICODE = {"tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│", "tee": "┬",
           "bar": "│", "head": "▼"}
ASCII = {"tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|", "tee": "+",
         "bar": "|", "head": "v"}


def _parse(spec: str):
    items = []
    for raw in spec.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("->"):
            items.append(("arrow", line[2:].strip()))
        else:
            parts = [p.strip() for p in line.split("|") if p.strip()]
            if parts:
                items.append(("box", parts))
    if not any(kind == "box" for kind, _ in items):
        raise ValueError("no boxes in input; write lines like: Client | browser")
    return items


def render_stack(spec: str, ascii_only: bool = False, max_width: int = 100) -> str:
    chars = ASCII if ascii_only else UNICODE
    items = _parse(spec)
    inner = max(len(text) for kind, parts in items if kind == "box" for text in parts) + 2
    width = inner + 2
    center = width // 2
    longest_label = max((len(v) for k, v in items if k == "arrow"), default=0)
    widest = max(width, center + 2 + longest_label)
    if widest > max_width:
        raise ValueError(f"diagram would be {widest} columns wide; limit is {max_width}. "
                         "Shorten the labels or split the diagram.")
    lines: list[str] = []
    for index, (kind, value) in enumerate(items):
        if kind == "box":
            last_box = all(k != "box" for k, _ in items[index + 1:])
            lines.append(chars["tl"] + chars["h"] * inner + chars["tr"])
            for text in value:
                lines.append(chars["v"] + " " + text.ljust(inner - 1) + chars["v"])
            bottom = chars["bl"] + chars["h"] * inner + chars["br"]
            if not last_box:
                bottom = bottom[:center] + chars["tee"] + bottom[center + 1:]
            lines.append(bottom)
        else:
            pad = " " * center
            lines.append(pad + chars["bar"] + (" " + value if value else ""))
            lines.append(pad + chars["head"])
    return "\n".join(line.rstrip() for line in lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Draw aligned text boxes.")
    parser.add_argument("command", choices=["stack"])
    parser.add_argument("file", nargs="?", default="-")
    parser.add_argument("--ascii", action="store_true", help="use + - | v instead of box characters")
    parser.add_argument("--max-width", type=int, default=100)
    args = parser.parse_args(argv)
    try:
        if args.file == "-":
            spec = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8") as handle:
                spec = handle.read()
        print(render_stack(spec, args.ascii, args.max_width))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
