#!/usr/bin/env python3
"""Draw aligned text boxes so right borders never drift.

Usage:
    python3 diagram.py stack [--ascii] [--max-width N] [FILE]

Reads FILE (or stdin when FILE is omitted or "-"). Each input line is one of:
    Title | detail | detail     a box; the first part is the title, the rest are detail lines
    A | x || B | y || C | z     a row of boxes side by side (fan-out below an arrow, merge above one)
    -> label                    an arrow with a label, drawn between the boxes above and below
Blank lines are ignored. Single boxes share one width and one center column; boxes in a row share
one width, so borders always align. An arrow may not join two rows directly.
Prints the diagram; wrap it in a fenced code block in the answer. Exits 2 on bad input.
Standard library only.
"""
from __future__ import annotations

import argparse
import sys

UNICODE = {"tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│", "tee": "┬",
           "bar": "│", "head": "▼", "up": "┴", "cross": "┼", "lt": "├", "rt": "┤"}
ASCII = {"tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|", "tee": "+",
         "bar": "|", "head": "v", "up": "+", "cross": "+", "lt": "+", "rt": "+"}
GAP = 3  # spaces between boxes in a row


def _parse(spec: str):
    items = []
    for raw in spec.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("->"):
            items.append(("arrow", line[2:].strip()))
            continue
        groups = [[p.strip() for p in chunk.split("|") if p.strip()] for chunk in line.split("||")]
        groups = [g for g in groups if g]
        if len(groups) > 1:
            items.append(("row", groups))
        elif groups:
            items.append(("box", groups[0]))
    if not any(kind != "arrow" for kind, _ in items):
        raise ValueError("no boxes in input; write lines like: Client | browser")
    for index, (kind, _value) in enumerate(items):
        if kind != "arrow":
            continue
        above = items[index - 1][0] if index > 0 else None
        below = items[index + 1][0] if index + 1 < len(items) else None
        if above == "row" and below == "row":
            raise ValueError("an arrow cannot join two rows; put a single box between them")
    return items


def _box_lines(chars, parts, inner, tee_at=None):
    lines = [chars["tl"] + chars["h"] * inner + chars["tr"]]
    for text in parts:
        lines.append(chars["v"] + " " + text.ljust(inner - 1) + chars["v"])
    bottom = chars["bl"] + chars["h"] * inner + chars["br"]
    if tee_at is not None:
        bottom = bottom[:tee_at] + chars["tee"] + bottom[tee_at + 1:]
    lines.append(bottom)
    return lines


def _connector(chars, center, ends, fan_out):
    """One line joining the main column `center` with the box centers `ends`."""
    left, right = min(ends + [center]), max(ends + [center])
    row = [" "] * (right + 1)
    for col in range(left, right + 1):
        row[col] = chars["h"]
    for col in ends:
        if col == left:
            row[col] = chars["tl"] if fan_out else chars["bl"]
        elif col == right:
            row[col] = chars["tr"] if fan_out else chars["br"]
        else:
            row[col] = chars["tee"] if fan_out else chars["up"]
    if center in ends:
        if center == left:
            row[center] = chars["lt"]
        elif center == right:
            row[center] = chars["rt"]
        else:
            row[center] = chars["cross"]
    else:
        row[center] = chars["up"] if fan_out else chars["tee"]
    return "".join(row)


def render_stack(spec: str, ascii_only: bool = False, max_width: int = 100) -> str:
    chars = ASCII if ascii_only else UNICODE
    items = _parse(spec)
    singles = [text for kind, parts in items if kind == "box" for text in parts]
    single_inner = (max(len(t) for t in singles) + 2) if singles else 0
    single_w = single_inner + 2 if singles else 0
    row_geom = {}
    for index, (kind, groups) in enumerate(items):
        if kind == "row":
            inner = max(len(t) for g in groups for t in g) + 2
            box_w = inner + 2
            row_geom[index] = (inner, box_w, len(groups) * box_w + (len(groups) - 1) * GAP)
    width = max([single_w] + [g[2] for g in row_geom.values()])
    center = width // 2
    longest_label = max((len(v) for k, v in items if k == "arrow"), default=0)
    widest = max(width, center + 2 + longest_label)
    if widest > max_width:
        raise ValueError(f"diagram would be {widest} columns wide; limit is {max_width}. "
                         "Shorten the labels, use fewer boxes per row, or split the diagram.")

    def row_centers(index):
        _inner, box_w, total = row_geom[index]
        start = center - total // 2
        return [start + i * (box_w + GAP) + box_w // 2 for i in range(len(items[index][1]))]

    lines: list[str] = []
    for index, (kind, value) in enumerate(items):
        # A bottom tee only where an arrow leaves the box; otherwise it would dangle.
        more_boxes = index + 1 < len(items) and items[index + 1][0] == "arrow"
        if kind == "box":
            pad = " " * (center - single_w // 2)
            tee = single_w // 2 if more_boxes else None
            lines.extend(pad + line for line in _box_lines(chars, value, single_inner, tee))
        elif kind == "row":
            inner, box_w, total = row_geom[index]
            start = center - total // 2
            boxes = [_box_lines(chars, g, inner, box_w // 2 if more_boxes else None) for g in value]
            height = max(len(b) for b in boxes)
            for b in boxes:  # pad shorter boxes so bottoms line up
                while len(b) < height:
                    b.insert(len(b) - 1, chars["v"] + " " * inner + chars["v"])
            for r in range(height):
                lines.append(" " * start + (" " * GAP).join(b[r] for b in boxes))
        else:
            above = items[index - 1][0] if index > 0 else None
            below = items[index + 1][0] if index + 1 < len(items) else None
            label = (" " + value) if value else ""
            if above == "row":
                lines.append(_connector(chars, center, row_centers(index - 1), fan_out=False))
            lines.append(" " * center + chars["bar"] + label)
            if below == "row":
                ends = row_centers(index + 1)
                lines.append(_connector(chars, center, ends, fan_out=True))
                heads = [" "] * (max(ends) + 1)
                for col in ends:
                    heads[col] = chars["head"]
                lines.append("".join(heads))
            else:
                lines.append(" " * center + chars["head"])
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
    # Windows pipes default to a legacy code page before Python 3.15.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
