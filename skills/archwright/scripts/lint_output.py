#!/usr/bin/env python3
"""Check an archwright design answer against the output contract.

Usage:
    python3 lint_output.py [--depth quick|standard|deep] [--mode MODE] [--max-width N] [FILE]

MODE is greenfield (default), scaleup, decide, review, cost, cloud, production, or feature. Section headings are
required for greenfield (by depth) and cloud; decide requires one decision block.

Reads FILE (or stdin when FILE is omitted or "-"), prints one line per problem as
"LINT <code> line <n>: <message>", and exits 1 when there are problems, else 0.
Standard library only.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import score

STANDARD_SECTIONS = [
    "REQUIREMENTS", "NAPKIN", "ARCHITECTURE", "DATA MODEL", "FLOW", "DECISIONS",
    "FAILURE", "SECURITY", "DEPLOYMENT", "OPERATIONS", "CODE SKELETON", "EVOLUTION",
]
QUICK_SECTIONS = ["REQUIREMENTS", "NAPKIN", "ARCHITECTURE", "DECISIONS", "FAILURE", "SECURITY", "DEPLOYMENT"]
HEADINGS = {
    "REQUIREMENTS": "## 1. REQUIREMENTS AND NFRS", "NAPKIN": "## 2. NAPKIN MATH",
    "ARCHITECTURE": "## 3. ARCHITECTURE", "DATA MODEL": "## 4. DATA MODEL AND API",
    "FLOW": "## 5. REQUEST FLOWS", "DECISIONS": "## 6. DECISIONS", "FAILURE": "## 7. FAILURE MODES",
    "SECURITY": "## 8. SECURITY AND ABUSE", "DEPLOYMENT": "## 9. DEPLOYMENT AND CLOUD MAPPING",
    "OPERATIONS": "## 10. OPERATIONS", "CODE SKELETON": "## 11. CODE SKELETON", "EVOLUTION": "## 12. EVOLUTION",
}
DEPTHS = {"quick": QUICK_SECTIONS, "standard": STANDARD_SECTIONS, "deep": STANDARD_SECTIONS}

# Required sections for answers that are not a greenfield design (see SKILL.md, section 2).
# None means "use the depth table"; an empty list means no section headings are required.
MODE_SECTIONS = {
    "greenfield": None,
    "scaleup": [],
    "decide": [],
    "review": [],
    "cost": [],
    "cloud": ["ARCHITECTURE", "DEPLOYMENT", "OPERATIONS"],
    "production": [],
    "feature": [],
}

DECISION_FIELDS = ["Context", "Options", "Chosen", "Because", "Gave up", "Revisit if"]
OPTIONAL_FIELDS = ["Risk"]
VAGUE_REVISIT = {"if needed", "as needed", "when needed", "if necessary", "later", "n/a", "none", "tbd"}

_DECISION_START = re.compile(r"^\s*D(\d+)\s{2,}\S")
_BLOCK_END = re.compile(r"^(\d+\.\s+[A-Z]|\s*#{1,6}\s)")
_FIELD = re.compile(
    r"^\s+(Context|Options|Chosen|Because|Gave up|Revisit if|Risk)\s*:\s*(.*)$", re.IGNORECASE
)
_EVIDENCE = re.compile(r"\b[FNAR]\d+\b|\d")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
_BORDER_RUN = set("─┬┴┼")
_LEFT_OK = set("│├└")
_RIGHT_OK = set("│┤┘")


@dataclass(frozen=True)
class Finding:
    code: str
    line: int
    message: str


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _fence_marker(line: str):
    stripped = line.strip()
    m = re.match(r"^(`{3,}|~{3,})", stripped)
    return (m.group(1)[0], len(m.group(1)), stripped[m.end():].strip()) if m else None


def _code_blocks(text: str):
    """Return (blocks, unclosed). A block is (first_content_line_number, [lines])."""
    blocks, unclosed = [], []
    open_marker = None
    start = 0
    buf: list[str] = []
    for number, line in enumerate(_normalize(text).split("\n"), start=1):
        marker = _fence_marker(line)
        if open_marker is None:
            if marker:
                open_marker, start, buf = marker, number, []
        elif marker and marker[0] == open_marker[0] and marker[1] >= open_marker[1] and not marker[2]:
            blocks.append((start + 1, buf))
            open_marker = None
        else:
            buf.append(line)
    if open_marker is not None:
        unclosed.append(start)
        blocks.append((start + 1, buf))
    return blocks, unclosed


def check_fences(text: str) -> list[Finding]:
    _, unclosed = _code_blocks(text)
    return [Finding("UNCLOSED_FENCE", n, "code fence opened here is never closed") for n in unclosed]


def check_width(text: str, max_width: int) -> list[Finding]:
    found = []
    blocks, _ = _code_blocks(text)
    for first, lines in blocks:
        for offset, line in enumerate(lines):
            width = len(line.expandtabs(4).rstrip())
            if width > max_width:
                found.append(Finding("WIDTH", first + offset, f"line is {width} columns, limit {max_width}"))
    return found


def check_box_alignment(text: str) -> list[Finding]:
    found = []
    blocks, _ = _code_blocks(text)
    for first, lines in blocks:
        rows = [line.expandtabs(4) for line in lines]
        for r, row in enumerate(rows):
            for c, ch in enumerate(row):
                if ch != "┌":
                    continue
                d = c + 1
                while d < len(row) and row[d] in _BORDER_RUN:
                    d += 1
                if d >= len(row) or row[d] != "┐":
                    continue
                nxt = rows[r + 1] if r + 1 < len(rows) else ""
                if any(col < len(nxt) and nxt[col] in "▼v" for col in (c, d)):
                    continue  # a fan-out connector line with arrowheads under it, not a box top
                closed = False
                for r2 in range(r + 1, len(rows)):
                    below = rows[r2]
                    left = below[c] if c < len(below) else ""
                    right = below[d] if d < len(below) else ""
                    if left == "└":
                        if right != "┘":
                            found.append(Finding("BOX_MISALIGNED", first + r2, f"bottom-right corner not under column {d + 1}"))
                        closed = True
                        break
                    if left not in _LEFT_OK or right not in _RIGHT_OK:
                        found.append(Finding("BOX_MISALIGNED", first + r2, f"box border breaks at column {c + 1} or {d + 1}"))
                        closed = True
                        break
                if not closed:
                    found.append(Finding("BOX_MISALIGNED", first + r, "box opened here has no bottom border"))
    return found


def check_sections(text: str, depth: str, mode: str = "greenfield") -> list[Finding]:
    if depth not in DEPTHS:
        raise ValueError(f"unknown depth: {depth}")
    if mode not in MODE_SECTIONS:
        raise ValueError(f"unknown mode: {mode}")
    body = _normalize(text)
    found = []
    required = DEPTHS[depth] if MODE_SECTIONS[mode] is None else MODE_SECTIONS[mode]
    last_pos: int | None = None
    last_keyword = ""
    for keyword in required:
        stem = re.escape(keyword[:-1] if keyword.endswith("S") else keyword)
        if keyword == "FLOW":
            stem = r"(?:REQUEST\s+)?FLOW"
        # A section must start a heading line (Markdown heading, bold title, or numbered
        # heading). A prose sentence that merely contains the word does not count.
        pattern = (
            r"^\s*(?:(?:#{1,6}\s+|\d+[.)]\s+)(?:\*\*|__)?|(?:\*\*|__)\s*)"
            r"(?:\d+[.)]\s+)?(?:\*\*|__)?"
            + stem
            + r"S?(?![A-Za-z])"
        )
        match = re.search(pattern, body, re.IGNORECASE | re.MULTILINE)
        if not match:
            found.append(Finding("MISSING_SECTION", 1,
                                 f"missing section: {keyword}; use the heading '{HEADINGS[keyword]}'"
                                 " exactly, do not rename it"))
            continue
        if last_pos is not None and match.start() < last_pos:
            line = body.count("\n", 0, match.start()) + 1
            found.append(Finding(
                "SECTION_ORDER", line,
                f"section {keyword} appears before {last_keyword}; keep the contract section order",
            ))
        if last_pos is None or match.start() >= last_pos:
            last_pos = match.start()
            last_keyword = keyword
    return found


def _decision_blocks(text: str):
    lines = _normalize(text).split("\n")
    blocks, current = [], None
    for number, line in enumerate(lines, start=1):
        m = _DECISION_START.match(line)
        if m:
            if current:
                blocks.append(current)
            current = {"id": "D" + m.group(1), "line": number, "fields": {}, "last": None}
            continue
        if current is None:
            continue
        if _BLOCK_END.match(line):
            blocks.append(current)
            current = None
            continue
        fm = _FIELD.match(line)
        if fm:
            name = next(f for f in DECISION_FIELDS + OPTIONAL_FIELDS if f.lower() == fm.group(1).lower())
            current["fields"][name] = fm.group(2).strip()
            current["last"] = name
        elif line.strip() and current["last"] and line.startswith((" ", "\t")):
            current["fields"][current["last"]] += " " + line.strip()
    if current:
        blocks.append(current)
    return blocks


def check_decisions(text: str) -> list[Finding]:
    found = []
    for block in _decision_blocks(text):
        fields, ident, line = block["fields"], block["id"], block["line"]
        for name in DECISION_FIELDS:
            if name not in fields:
                found.append(Finding("DECISION_FIELD", line, f"{ident} is missing field: {name}"))
        if "Options" in fields and len(re.findall(r"\([a-z]\)", fields["Options"])) < 2:
            found.append(Finding("DECISION_OPTIONS", line, f"{ident} needs at least two options written as (a) (b)"))
        if "Because" in fields and not _EVIDENCE.search(fields["Because"]):
            found.append(Finding("DECISION_BECAUSE", line, f"{ident} reason cites no requirement, assumption, or number"))
        if "Revisit if" in fields:
            value = fields["Revisit if"].strip().lower().rstrip(".")
            if value in VAGUE_REVISIT or len(value) < 8:
                found.append(Finding("DECISION_REVISIT", line, f"{ident} revisit trigger is not observable"))
    return found


def check_references(text: str) -> list[Finding]:
    body = _normalize(text)
    defined = set(re.findall(r"^\s*(?:[-*]\s+|\|\s*)?(?:\*\*|__)?((?:F|N|D)\d+)(?:\*\*|__)?\s*(?:[:|.\-–—]|\s{2,})\s*\S", body, re.MULTILINE))
    defined |= set(re.findall(r"\b((?:F|N|D)\d+)(?:\*\*|__)?:", body))
    found, seen = [], set()
    for number, line in enumerate(body.split("\n"), start=1):
        for ref in re.findall(r"\b(?:F|N|D)\d+\b", line):
            if ref not in defined and ref not in seen:
                seen.add(ref)
                found.append(Finding("UNDEFINED_REF", number, f"reference to undefined {ref}"))
    return found


def check_emoji(text: str) -> list[Finding]:
    found = []
    for number, line in enumerate(_normalize(text).split("\n"), start=1):
        m = _EMOJI.search(line)
        if m:
            found.append(Finding("EMOJI", number, f"emoji or pictograph U+{ord(m.group(0)):04X}; do not carry meaning in symbols"))
    return found


def check_scores(text: str) -> list[Finding]:
    """Recompute weighted service-fit totals through the shared calculator in score.py."""
    return [Finding(issue.code, issue.line, issue.message) for issue in score.verify_text(text)]


# Explicit arithmetic of the form "100,000 / 86,400 = 1.16". This is deliberately narrow: it checks
# arithmetic the answer actually shows, not numbers buried in prose. A number stated without its
# inputs cannot be validated by a regular expression; the structured `napkin.py check` route is the
# transparent boundary for those claims.
_RATE_NUMBER = r"-?(?:\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)"
_RATE_LINE = re.compile(
    r"(?<![\d.])(?P<num>" + _RATE_NUMBER + r")\s*/\s*"
    r"(?P<den>" + _RATE_NUMBER + r")\s*[=≈~]\s*"
    r"(?P<claimed>" + _RATE_NUMBER + r")\s*(?P<percent>%)?"
)


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def check_rate_math(text: str) -> list[Finding]:
    """Check shown divisions such as daily total / 86,400 = per-second rate."""
    found = []
    for number, line in enumerate(_normalize(text).split("\n"), start=1):
        for match in _RATE_LINE.finditer(line):
            prefix = line[:match.start("num")].rstrip()
            # Do not read the tail of a product, ratio chain, or additive expression as a
            # standalone division: the other operands are part of the stated formula.
            if prefix.endswith(("\u00d7", "*", "\u00b7", "/", "+", "-", "(")) \
                    or re.search(r"(?:^|\s)x$", prefix):
                continue
            numerator = _number(match.group("num"))
            denominator = _number(match.group("den"))
            claimed = _number(match.group("claimed"))
            is_percent = bool(match.group("percent"))
            if denominator == 0:
                found.append(Finding("RATE_MATH", number, "division by zero in a stated rate"))
                continue
            actual = numerator / denominator * (100 if is_percent else 1)
            unit = "%" if is_percent else ""
            if not all(map(math.isfinite, (numerator, denominator, actual, claimed))):
                found.append(Finding("RATE_MATH", number, "stated rate arithmetic is not finite"))
                continue
            # Allow five percent relative error plus half a unit in the last decimal place
            # actually printed, so 0.0278 written as 0.03 is accepted. Do not use a broad
            # absolute floor: 1 / 1000 = 0.05 must still fail.
            try:
                shown = Decimal(match.group("claimed").replace(",", ""))
                exponent = shown.as_tuple().exponent
                half_unit = float(Decimal(5) * (Decimal(10) ** (exponent - 1))) \
                    if isinstance(exponent, int) else 0.0
            except (InvalidOperation, OverflowError, ValueError):
                half_unit = 0.0
            tolerance = max(abs(actual) * 0.05, half_unit) + 1e-12
            if abs(actual - claimed) > tolerance:
                found.append(Finding(
                    "RATE_MATH", number,
                    f"stated {numerator:g} / {denominator:g} = {claimed:g}{unit}, but the result is "
                    f"{actual:.6g}{unit}; show the correct arithmetic or state the assumption that changes it",
                ))
    return found


_SPOF_STRUCTURE = re.compile(
    r"^\s*Component\b.*\b(?:Copies|Zones|SPOF)\b|\|\s*(?:SPOF\?|Redundancy|Copies|Zones)\b",
    re.IGNORECASE | re.MULTILINE,
)
_SPOF_POSITIVE = re.compile(
    r"\bno\s+(?:single[-\s]+)?(?:point\s+of\s+failure|SPOF)\b"
    r"|\b(?:SPOF|single\s+point\s+of\s+failure)\s+(?:table|pass|check)\b",
    re.IGNORECASE,
)
_SPOF_NEGATION = re.compile(
    r"\b(?:no|not|without|missing|lacks?|absent|omitted|none|need(?:s|ed)?|require(?:s|d)?)\b"
    r"[^.;\n]{0,30}\b(?:SPOF|single\s+point\s+of\s+failure)\b"
    r"[^.;\n]{0,30}\b(?:table|analysis|pass|section|check|row|list|documented|provided|included)\b"
    r"|\b(?:SPOF|single\s+point\s+of\s+failure)\b[^.;\n]{0,25}"
    r"\b(?:table|analysis|pass|section|check|row|list)?\s*(?:is|are)?\s*"
    r"(?:not\s+(?:present|included|provided|documented|covered|shown|analyzed)|"
    r"missing|absent|omitted|undefined|tbd|n/?a|lacking|required)\b",
    re.IGNORECASE,
)
_RPO = re.compile(r"\bRPO\b", re.IGNORECASE)
_RPO_NEGATION = re.compile(
    r"\bno\s+(?:defined\s+|stated\s+|specified\s+|explicit\s+)?RPO\b"
    r"|\b(?:not|without|missing|lacks?|absent|omitted|none)\b[^.;\n]{0,20}\bRPO\b"
    r"|\bRPO\b[^.;\n]{0,25}\b(?:is|are)?\s*"
    r"(?:not\s+(?:defined|set|specified|stated|given|present|included)|"
    r"missing|absent|omitted|undefined|tbd|unknown|n/?a|lacking|none)\b",
    re.IGNORECASE,
)
_RPO_TARGET_WORD = re.compile(
    r"\d|\b(?:zero|no\s+(?:data\s+)?loss|seconds?|minutes?|hours?|days?)\b",
    re.IGNORECASE,
)


def check_spof(text: str, depth: str, mode: str) -> list[Finding]:
    """Standard and deep greenfield designs and production plans need the single point of failure pass.

    A bare keyword is not a pass: the text needs a SPOF table/header shape, a positive no-SPOF
    statement, or an explicit SPOF pass/check statement, and a negated mention does not count.
    """
    needed = (mode == "greenfield" and depth in ("standard", "deep")) or mode == "production"
    if not needed:
        return []
    body = _normalize(text)
    non_negated = "\n".join(line for line in body.split("\n")
                            if not _SPOF_NEGATION.search(line))
    if _SPOF_STRUCTURE.search(non_negated) or _SPOF_POSITIVE.search(non_negated):
        return []
    return [Finding("NO_SPOF_PASS", 1, "no single point of failure (SPOF) table; see design-review-checklist.md")]


def check_data_protection(text: str, depth: str, mode: str) -> list[Finding]:
    """Standard and deep designs and production plans must state backup targets (RPO)."""
    needed = (mode == "greenfield" and depth in ("standard", "deep")) or mode == "production"
    if not needed:
        return []
    lines = _normalize(text).split("\n")
    for index, line in enumerate(lines):
        if not _RPO.search(line) or _RPO_NEGATION.search(line):
            continue
        next_line = lines[index + 1] if index + 1 < len(lines) else ""
        if _RPO_TARGET_WORD.search(line + " " + next_line):
            return []
    return [Finding("NO_DATA_PROTECTION", 1, "no RPO stated; add the data protection table (data-management.md)")]


def check_decide_has_block(text: str) -> list[Finding]:
    if _decision_blocks(text):
        return []
    return [Finding("NO_DECISION_BLOCK", 1, "decide mode needs one decision block (D1 ...)")]


def lint(text: str, depth: str = "standard", max_width: int = 100, mode: str = "greenfield") -> list[Finding]:
    found = (
        check_sections(text, depth, mode)
        + check_fences(text)
        + check_width(text, max_width)
        + check_box_alignment(text)
        + check_decisions(text)
        + check_references(text)
        + check_emoji(text)
        + check_scores(text)
        + check_rate_math(text)
        + check_spof(text, depth, mode)
        + check_data_protection(text, depth, mode)
    )
    if mode == "decide":
        found += check_decide_has_block(text)
    return sorted(found, key=lambda f: (f.line, f.code))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Lint an archwright design answer.")
    parser.add_argument("file", nargs="?", default="-", help="file to check, or - for stdin")
    parser.add_argument("--depth", choices=sorted(DEPTHS), default="standard")
    parser.add_argument("--max-width", type=int, default=100)
    parser.add_argument("--mode", choices=sorted(MODE_SECTIONS), default="greenfield",
                        help="answer shape; only greenfield and cloud demand section headings")
    args = parser.parse_args(argv)
    try:
        if args.file == "-":
            text = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
    except OSError as exc:
        print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
        return 2
    findings = lint(text, args.depth, args.max_width, args.mode)
    for f in findings:
        print(f"LINT {f.code} line {f.line}: {f.message}")
    return 1 if findings else 0


if __name__ == "__main__":
    # Windows pipes default to a legacy code page before Python 3.15.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
