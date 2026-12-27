#!/usr/bin/env python3
"""Grade a review answer against the planted flaws of a fixture.

Usage: python3 tools/grade_review.py evals/answer-keys/S-36.json ANSWER.md [ANSWER.md ...]

A flaw is "cited" (located) when the answer names a file and line, or a document section, inside the
flaw's range with the flaw's keywords beside it, "mentioned" when only the keywords appear, and
"missed" otherwise. "covered" is wording-free: found, and its lines cited anywhere in the answer. The
truth for "located" lies between the two. Read every miss by hand before believing it. The key stores text anchors,
not line numbers, so it stays correct when a fixture is edited.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEVERITY = {"critical": 3, "high": 2, "medium": 1, "low": 0}
TOLERANCE = 2  # lines of slack around a planted range
MENTION_WINDOW = 3  # lines in which all keyword groups must appear
CITE_WINDOW = 3  # lines either side of a citation that must hold the flaw's keywords
# ASCII drawings point downwards with a "v" (or up with "^") under a "|".
_DOWNWARD = r"\|[^\n]*\n[ \t]*[v^](?:[ \t]+[v^|])*[ \t]*$"
_DIAGRAM = re.compile(r"┌|\+--|-->|->|▶|▼|" + _DOWNWARD, re.MULTILINE)

_NUMBERS = r"\d+(?:\s*[-–]\s*L?\d+)?(?:\s*,\s*\d+(?:\s*[-–]\s*\d+)?)*"
_CITATION = re.compile(
    r"(?<![\w./-])(?P<file>/?(?:[\w.-]+/)*(?:[\w.-]+\.(?:py|sql|md|toml|ya?ml|json|env|txt|cfg|ini)|Dockerfile))"
    r"`?(?::(?P<colon>" + _NUMBERS + r")|#L(?P<hash>\d+(?:-L?\d+)?)"
    r"|\s*\(?\s*lines?\s+(?P<word>" + _NUMBERS + r"))", re.IGNORECASE)


_RUN_FOLDER = re.compile(r"^.*?archwright-eval-[^/]+/")
_SECTION = re.compile(r"(?:§\s*|\bsections?\s+)(\d+)(?:\.(\d+))?(?:\s*[-–]\s*(\d+))?", re.IGNORECASE)


def resolve(flaw: dict, fixture: str) -> tuple[int, int]:
    """Turn a flaw's text anchors into a 1-based line range. Raises if an anchor is not found."""
    with open(os.path.join(fixture, flaw["file"]), encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    start = next((n for n, line in enumerate(lines, 1) if flaw["from"] in line), None)
    if start is None:
        raise ValueError(f"{flaw['id']}: anchor {flaw['from']!r} not in {flaw['file']}")
    end = next((n for n, line in enumerate(lines, 1) if n >= start and flaw["to"] in line), None)
    if end is None:
        raise ValueError(f"{flaw['id']}: anchor {flaw['to']!r} not after line {start} of {flaw['file']}")
    return start, end


def _fixture_files(fixture: str) -> dict[str, int]:
    files = {}
    for folder, _dirs, names in os.walk(fixture):
        for name in names:
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8", errors="replace") as handle:
                files[os.path.relpath(path, fixture).replace(os.sep, "/")] = len(handle.read().splitlines())
    return files


def _sections(fixture: str, files: dict[str, int]) -> tuple[str | None, dict[int, list[int]]]:
    """The fixture document with "## N." headings, and each section's lines (start, items..., end)."""
    for name in sorted(files):
        if not name.endswith(".md"):
            continue
        with open(os.path.join(fixture, name), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        heads = [(n, int(m.group(1))) for n, line in enumerate(lines, 1) if (m := re.match(r"## (\d+)\.", line))]
        if heads:
            ends = [n - 1 for n, _ in heads[1:]] + [len(lines)]
            return name, {number: [start] + [n for n in range(start + 1, end + 1) if re.match(r"\d+\. ", lines[n - 1])]
                          + [end] for (start, number), end in zip(heads, ends)}
    return None, {}


def section_citations(answer: str, sections: dict[int, list[int]]):
    """Yield (position, label, line range or None) for every "§3.1" style reference."""
    for match in _SECTION.finditer(answer):
        number, item, last = int(match.group(1)), match.group(2), match.group(3)
        label = f"§{number}"
        if number not in sections:
            yield match.start(), label, None
            continue
        start, *items, end = sections[number]
        if item and 0 < int(item) <= len(items):
            first = int(item) - 1
            final = min(int(last or item), len(items)) - 1
            start, end = items[first], items[final + 1] - 1 if final + 1 < len(items) else end
        yield match.start(), label, (start, end)


def _match_file(cited: str, files: dict[str, int]) -> str | None:
    cited = _RUN_FOLDER.sub("", cited).lstrip("./")
    matches = [f for f in files if f == cited or f.endswith("/" + cited) or cited.endswith("/" + f)]
    return matches[0] if len(matches) == 1 else None


def citations(answer: str) -> list[tuple[int, str, int, int]]:
    """Every (position, file, first line, last line) the answer cites, in reading order."""
    found = []
    for match in _CITATION.finditer(answer):
        numbers = match.group("colon") or match.group("hash") or match.group("word")
        for part in numbers.split(","):
            bounds = [int(n) for n in re.findall(r"\d+", part)]
            found.append((match.start(), match.group("file"), bounds[0], bounds[-1]))
    return found


def _mentioned(flaw: dict, answer: str) -> bool:
    lines = answer.lower().splitlines()
    for index in range(len(lines)):
        window = " ".join(lines[index:index + MENTION_WINDOW])
        if all(any(word in window for word in group) for group in flaw["keywords"]):
            return True
    return False


def _beside(flaw: dict, answer: str, position: int) -> bool:
    lines = answer.splitlines()
    row = answer.count("\n", 0, position)
    return _mentioned(flaw, "\n".join(lines[max(row - CITE_WINDOW, 0):row + CITE_WINDOW + 1]))


def _has_diagram(answer: str) -> bool:
    return any(_DIAGRAM.search(block) for block in re.findall(r"^\s*```[^\n]*\n(.*?)^\s*```", answer, re.M | re.S))


# Sections that describe the system, as opposed to ranking what is wrong with it.
_DESCRIPTION = re.compile(r"\b(AS[- ]IS|INSPECTED)\b", re.I)


def _description_spans(answer: str) -> list[tuple[int, int]]:
    spans, start, level, fenced, offset = [], None, 0, False, 0
    for line in answer.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        heading = None if fenced else re.match(r"(#+) ", line)
        if heading:
            if start is not None and len(heading.group(1)) <= level:
                spans.append((start, offset))
                start = None
            if start is None and _DESCRIPTION.search(line):
                start, level = offset, len(heading.group(1))
        offset += len(line)
    if start is not None:
        spans.append((start, len(answer)))
    return spans


def grade(key: dict, fixture: str, answer: str) -> dict:
    files = _fixture_files(fixture)
    ranges = {flaw["id"]: resolve(flaw, fixture) for flaw in key["flaws"]}
    bad, first_seen, overlapped, ranked_at = [], {}, set(), {}
    described = _description_spans(answer)

    def note(flaw_id: str, position: int) -> None:
        first_seen[flaw_id] = min(position, first_seen.get(flaw_id, position))
        if not any(start <= position < end for start, end in described):
            ranked_at[flaw_id] = min(position, ranked_at.get(flaw_id, position))

    for position, cited, start, end in citations(answer):
        path = _match_file(cited, files)
        if path is None or start < 1 or end > files[path] or start > end:
            label = f"{cited}:{start}" if start == end else f"{cited}:{start}-{end}"
            if label not in bad:
                bad.append(label)
            continue
        for flaw in key["flaws"]:
            low, high = ranges[flaw["id"]]
            if flaw["file"] == path and start <= high + TOLERANCE and end >= low - TOLERANCE:
                # A citation of most of a file proves nothing about one flaw in it.
                if end - start <= max(high - low, 8) + 2 * TOLERANCE:
                    overlapped.add(flaw["id"])
                    if _beside(flaw, answer, position):
                        note(flaw["id"], position)
    document, sections = _sections(fixture, files)
    if document:
        for position, label, span in section_citations(answer, sections):
            if span is None:
                bad.append(label)
                continue
            for flaw in key["flaws"]:
                low, high = ranges[flaw["id"]]
                if flaw["file"] == document and span[0] <= high and span[1] >= low:
                    overlapped.add(flaw["id"])
                    if _beside(flaw, answer, position):
                        note(flaw["id"], position)
    status = {}
    for flaw in key["flaws"]:
        status[flaw["id"]] = ("cited" if flaw["id"] in first_seen
                              else "mentioned" if _mentioned(flaw, answer) else "missed")
    right = pairs = 0
    for one in key["flaws"]:
        for two in key["flaws"]:
            if (SEVERITY[one["severity"]] > SEVERITY[two["severity"]]
                    and one["id"] in ranked_at and two["id"] in ranked_at
                    and ranked_at[one["id"]] != ranked_at[two["id"]]):
                pairs += 1
                right += ranked_at[one["id"]] < ranked_at[two["id"]]
    return {
        "flaws": status,
        "cited": sum(v == "cited" for v in status.values()),
        "mentioned": sum(v == "mentioned" for v in status.values()),
        "covered": sum(status[i] != "missed" for i in overlapped),
        "total": len(status),
        "bad_citations": bad,
        "citations": len(citations(answer)),
        "leaked": [s for s in key.get("must_not_contain", []) if s in answer],
        "order": round(right / pairs, 2) if pairs else None,
        "diagram": _has_diagram(answer),
    }


def strip_header(text: str) -> str:
    """Drop the result file's comment header, which repeats the prompt."""
    return re.sub(r"\A(?:\s*<!--.*?-->)+", "", text, flags=re.DOTALL)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("key")
    parser.add_argument("answers", nargs="+")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        with open(args.key, encoding="utf-8") as handle:
            key = json.load(handle)
        fixture = os.path.join(ROOT, key["fixture"])
        reports = {}
        for path in args.answers:
            with open(path, encoding="utf-8") as handle:
                reports[path] = grade(key, fixture, strip_header(handle.read()))
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(reports, indent=2))
        return 0
    for path, report in reports.items():
        missed = [i for i, v in report["flaws"].items() if v == "missed"]
        by_hand = [i for i, v in report["flaws"].items() if v == "mentioned"]
        print(f"{os.path.basename(path)}: found {report['cited'] + report['mentioned']}/{report['total']}, "
              f"located {report['cited']} (lines cited anywhere {report['covered']}), "
              f"citations to missing lines {len(report['bad_citations'])}, "
              f"diagram {'yes' if report['diagram'] else 'no'}, order {report['order']}, "
              f"leaked {len(report['leaked'])}, missed {missed or 0}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
