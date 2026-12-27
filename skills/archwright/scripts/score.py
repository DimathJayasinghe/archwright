#!/usr/bin/env python3
"""Compute and verify weighted service-fit scores.

Usage:
    python3 score.py [--weights 3,2,2,1.5,0.5,1] [--normalize] [--role NAME] [--json] [FILE]
    python3 score.py --verify ANSWER.md

Input (FILE or stdin): one candidate per line, "name: fit ops rel cost lock team", each score 1-5.
A pipe table row is also accepted ("name | 5 | 4 | 4 | 4 | 4 | 5"). Lines that are empty or start
with # are ignored. Example:

    Managed PostgreSQL: 5 4 4 4 4 5
    Self-run PostgreSQL on VM: 5 1 2 5 5 4

Prints a table sorted by computed total, with the formula for the top row. Totals are computed with
Decimal arithmetic, never floating point, and displayed rounded half-up to one decimal place.

Weights must be positive and sum to 10 so totals are out of 50. Use --normalize to scale a stated
weight set to 10 and print the normalized values explicitly. --json emits a traceable record:
criteria, weights, every input score, the formula, the computed total, the rank, and the rating.

--verify reads an answer and recomputes every service-fit row it can identify (whitespace or pipe
tables, with optional rank prefixes and a stated weights line). It exits 1 on a wrong total, a
non-descending ranking table, a "chosen" row that is not the highest, or a bad weights line. This is
the deterministic connection between the calculator and the answer the agent actually presents.

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CRITERIA = ["Fit", "Ops", "Rel", "Cost", "Lock", "Team"]
DEFAULT_WEIGHTS = (Decimal("3"), Decimal("2"), Decimal("2"), Decimal("1.5"), Decimal("0.5"), Decimal("1"))
WEIGHT_SUM = Decimal("10")
TOTAL_PLACES = Decimal("0.1")
TOTAL_TOLERANCE = Decimal("0.05") + Decimal("0.000000001")
# Some tables show the sum before the total ("15 + 8 + ... 41.5" or "5x3 + 4x2 + ... = 41.5").
_TERM = r"\d+(?:\.\d+)?(?:\s*[x*\u00d7]\s*\d+(?:\.\d+)?)?"
_WORKING = r"(?:" + _TERM + r"(?:\s*\+\s*" + _TERM + r")+(?:\s*=\s*\|?\s*|\s*\|\s*|\s+))?"
_SCORE_ROW = re.compile(
    r"(?<=[\s|])"
    + r"(?:\s*\|\s*|\s+)".join([r"([1-5])"] * 6)
    + r"\s*\|?\s*" + _WORKING
    + r"(\d+(?:\.\d+)?)(?![\d.])(?!\s*(?:[+*\u00d7]|x\s*\d))"
)
_WEIGHT_WORDS = ("fit", "ops", "rel", "cost", "lock", "team")
_WEIGHT_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_NEGATED_CHOSEN = re.compile(r"\b(?:not|never)\s+(?:the\s+)?chosen\b|\bchosen\s*[:=]\s*(?:no|false)\b",
                             re.IGNORECASE)


def _is_chosen(verdict: str) -> bool:
    """True for a positive 'chosen' marker, not negated prose such as 'not chosen'."""
    low = _NEGATED_CHOSEN.sub(" ", verdict.lower())
    return re.search(r"\bchosen\b", low) is not None


@dataclass(frozen=True)
class ScoreIssue:
    """A deterministic problem found in an answer's service-fit table."""

    code: str
    line: int
    message: str


def _decimal(text: str, what: str) -> Decimal:
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, AttributeError) as exc:
        raise ValueError(f"{what} must be a number, got {text!r}") from exc
    if not value.is_finite():
        raise ValueError(f"{what} must be finite, got {text!r}")
    return value


def parse_weights(text: str, normalize: bool = False) -> list[Decimal]:
    """Parse six positive weights. They must sum to 10 unless normalize is true."""
    parts = [_decimal(p, "weight") for p in text.split(",") if p.strip()]
    if len(parts) != len(CRITERIA):
        raise ValueError(f"need {len(CRITERIA)} weights, got {len(parts)}")
    if any(w <= 0 for w in parts):
        raise ValueError("weights must be positive")
    total = sum(parts, Decimal(0))
    if normalize:
        return _normalize(parts, total)
    if abs(total - WEIGHT_SUM) > Decimal("1e-9"):
        raise ValueError(f"weights must sum to 10, got {total:g}; use --normalize to rescale them")
    return parts


def _normalize(parts: list[Decimal], total: Decimal) -> list[Decimal]:
    """Scale weights to sum exactly 10, quantized to six places with the residual on the last weight."""
    scaled = [(p * WEIGHT_SUM / total).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) for p in parts]
    scaled[-1] += WEIGHT_SUM - sum(scaled, Decimal(0))
    if any(w <= 0 for w in scaled):
        raise ValueError("normalized weights must stay positive")
    return scaled


def parse_rows(lines) -> list[tuple[str, list[int]]]:
    """Parse candidate rows. Reject empty names, duplicate names, and malformed scores."""
    rows: list[tuple[str, list[int]]] = []
    seen: set[str] = set()
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            name, _, rest = line.rpartition(":")
            score_text = rest
        elif "|" in line:
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) != len(CRITERIA) + 1:
                raise ValueError(f"line {number}: expected 'name | six scores', got {len(cells)} cells")
            name, score_text = cells[0], " ".join(cells[1:])
        else:
            raise ValueError(f"line {number}: expected 'name: six scores' or a pipe row")
        name = name.strip()
        if not name:
            raise ValueError(f"line {number}: candidate name is empty")
        if name in seen:
            raise ValueError(f"line {number}: duplicate candidate {name!r}")
        seen.add(name)
        try:
            scores = [int(x) for x in score_text.split()]
        except ValueError as exc:
            raise ValueError(f"line {number}: scores must be whole numbers from 1 to 5") from exc
        if len(scores) != len(CRITERIA):
            raise ValueError(f"line {number}: need six scores from 1 to 5, got {len(scores)}")
        if not all(1 <= s <= 5 for s in scores):
            raise ValueError(f"line {number}: need six scores from 1 to 5")
        rows.append((name, scores))
    if not rows:
        raise ValueError("no candidates given")
    return rows


def total(scores: list[int], weights: list[Decimal]) -> Decimal:
    """Weighted total with exact decimal arithmetic."""
    return sum((Decimal(s) * w for s, w in zip(scores, weights)), Decimal(0))


def rating(value: Decimal | float) -> str:
    value = Decimal(str(value))
    if value >= Decimal("40"):
        return "strong fit"
    if value >= Decimal("30"):
        return "acceptable"
    return "poor fit"


def format_total(value: Decimal) -> str:
    """Round half-up to one decimal, the documented display rule."""
    return str(value.quantize(TOTAL_PLACES, rounding=ROUND_HALF_UP))


def _num(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _formula(scores: list[int], weights: list[Decimal]) -> str:
    return " + ".join(f"{s}x{_num(w)}" for s, w in zip(scores, weights))


def ranked(rows: list[tuple[str, list[int]]], weights: list[Decimal]):
    """Sort by computed total descending, then name, so the ranking is reproducible."""
    return sorted(rows, key=lambda r: (-total(r[1], weights), r[0]))


def render(rows, weights, role: str = "") -> str:
    order = ranked(rows, weights)
    width = max(9, max(len(n) for n, _ in order))
    wtext = ", ".join(f"{c.lower()} {_num(w)}" for c, w in zip(CRITERIA, weights))
    out = [f"Role: {role}   weights: {wtext}" if role else f"weights: {wtext}"]
    out.append(f"{'Candidate':<{width}}  " + " ".join(f"{c:>4}" for c in CRITERIA) + "   Total  Rating")
    for name, scores in order:
        t = total(scores, weights)
        out.append(f"{name:<{width}}  " + " ".join(f"{s:>4}" for s in scores)
                   + f"   {format_total(t):>5}  {rating(t)}")
    top = order[0]
    top_total = total(top[1], weights)
    tied = [name for name, scores in order[1:] if total(scores, weights) == top_total]
    label = "Top (tie)" if tied else "Top"
    out.append(f"{label}: {top[0]} = {_formula(top[1], weights)} = {format_total(top_total)}")
    if tied:
        out.append(f"Tied at {format_total(top_total)}: {', '.join([top[0], *tied])}")
    return "\n".join(out)


def render_json(rows, weights, role: str = "") -> str:
    order = ranked(rows, weights)
    records = []
    for rank, (name, scores) in enumerate(order, start=1):
        t = total(scores, weights)
        records.append({
            "rank": rank,
            "name": name,
            "scores": dict(zip([c.lower() for c in CRITERIA], scores)),
            "formula": _formula(scores, weights),
            "total": _num(t),
            "display_total": format_total(t),
            "rating": rating(t),
        })
    return json.dumps({
        "role": role,
        "criteria": [c.lower() for c in CRITERIA],
        "weights": [str(w) for w in weights],
        "max_total": "50",
        "records": records,
    }, indent=2)


def _weights_in(line: str):
    """Return six weights if the line states them, e.g. 'weights: fit 3, ops 2' or 'Fit(3) Ops(2)'."""
    low = line.lower()
    if "weight" not in low and not re.search(r"\bfit\s*\(", low):
        return None
    values = []
    for word in _WEIGHT_WORDS:
        m = re.search(r"\b" + word + r"\b\s*(?:\(|=|:)?\s*(" + _WEIGHT_NUMBER + r")", low)
        if not m:
            return None
        try:
            value = Decimal(m.group(1))
        except InvalidOperation:
            return None
        if not value.is_finite():
            return None
        values.append(value)
    return values


def _row_name(prefix: str) -> tuple[str, bool]:
    """Return (name, had_explicit_rank). A rank prefix is '1.' or '#1' at the start."""
    name = prefix.strip().strip("|").strip()
    ranked = bool(re.match(r"^(?:#\s*)?\d+[.)]\s+", name))
    name = re.sub(r"^(?:#\s*)?\d+[.)]\s+", "", name)  # optional rank prefix
    return name.strip(), ranked


def _role_key(name: str) -> str:
    """Group rows by the role prefix in 'database: managed PostgreSQL', when present."""
    if ":" not in name:
        return ""
    prefix = name.split(":", 1)[0].strip().lower()
    if 0 < len(prefix) <= 40 and not any(ch.isdigit() for ch in prefix):
        return prefix
    return ""


def verify_text(text: str) -> list[ScoreIssue]:
    """Recompute every service-fit row in an answer and check ranking and choice consistency.

    The parser is deliberately conservative: a row is recognised only when six values from 1 to 5
    are followed by a numeric total. That keeps ordinary prose and unrelated tables out. It is not a
    general natural-language extractor; an answer that states a total without its six inputs must
    be checked by the structured `napkin.py check` route or by a reader.
    """
    issues: list[ScoreIssue] = []
    weights = list(DEFAULT_WEIGHTS)
    rows: list[dict] = []
    saw_weights = False

    def flush():
        nonlocal rows
        groups: dict[str, list[dict]] = {}
        for row in rows:
            groups.setdefault(row["role"], []).append(row)
        for group in groups.values():
            if len(group) < 2:
                continue
            if any(row["ranked"] for row in group):
                for earlier, later in zip(group, group[1:]):
                    if later["total"] > earlier["total"] + TOTAL_TOLERANCE:
                        issues.append(ScoreIssue(
                            "SCORE_ORDER", later["line"],
                            f"{later['name']} ({format_total(later['total'])}) ranks below "
                            f"{earlier['name']} ({format_total(earlier['total'])}) but has a higher "
                            "total; sort by the computed total or remove the rank claim",
                        ))
                        break
            chosen = [r for r in group if _is_chosen(r["verdict"])]
            best = max(r["total"] for r in group)
            for row in chosen:
                if row["total"] < best - TOTAL_TOLERANCE:
                    winner = next(r for r in group if r["total"] == best)
                    issues.append(ScoreIssue(
                        "SCORE_CHOICE", row["line"],
                        f"{row['name']} is marked chosen ({format_total(row['total'])}) but "
                        f"{winner['name']} has the higher computed total ({format_total(best)})",
                    ))
        rows = []

    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), start=1):
        line = raw.rstrip()
        stated = _weights_in(line)
        if stated is not None:
            flush()
            if len(stated) != len(CRITERIA) or any(w <= 0 for w in stated) \
                    or abs(sum(stated, Decimal(0)) - WEIGHT_SUM) > Decimal("1e-9"):
                issues.append(ScoreIssue("SCORE_WEIGHTS", number,
                                         "stated weights must be six positive numbers summing to 10"))
                weights = list(DEFAULT_WEIGHTS)
            else:
                weights = stated
                saw_weights = True
            continue
        match = _SCORE_ROW.search(line)
        if not match:
            # A blank line, heading, table header/separator, or non-indented line ends the
            # current table block. Indented lines may be wrapped cells inside the same table.
            if rows and (not line.strip() or line.lstrip().startswith(("#", "|"))
                         or not line[0].isspace()):
                flush()
            continue
        name, has_rank = _row_name(line[:match.start()])
        if not name or name.lower() in {"candidate", "service", "component", "option"}:
            continue
        scores = [int(g) for g in match.groups()[:6]]
        try:
            claimed = Decimal(match.group(7))
        except InvalidOperation:
            continue
        computed = total(scores, weights)
        verdict = line[match.end():].strip().strip("|").strip()
        rows.append({"name": name, "scores": scores, "total": computed,
                     "line": number, "verdict": verdict, "ranked": has_rank,
                     "role": _role_key(name)})
        if format_total(computed) != format_total(claimed):
            issues.append(ScoreIssue(
                "SCORE_MATH", number,
                f"{name}: weighted total is {format_total(computed)}, not {format_total(claimed)}; "
                f"formula {_formula(scores, weights)} = {format_total(computed)}",
            ))
    flush()
    if not saw_weights and not rows and not issues:
        # No score table is not an error: most answers do not contain one.
        return []
    return issues


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Weighted service-fit scores, computed exactly.")
    parser.add_argument("file", nargs="?", default="-")
    parser.add_argument("--weights", default=",".join(_num(w) for w in DEFAULT_WEIGHTS))
    parser.add_argument("--normalize", action="store_true",
                        help="scale the stated weights to sum to 10 and print them")
    parser.add_argument("--role", default="")
    parser.add_argument("--json", action="store_true", help="emit a traceable JSON record")
    parser.add_argument("--verify", metavar="ANSWER", help="recompute score rows in an answer file")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            with open(args.verify, encoding="utf-8") as handle:
                issues = verify_text(handle.read())
            for issue in issues:
                print(f"SCORE {issue.code} line {issue.line}: {issue.message}")
            return 1 if issues else 0
        weights = parse_weights(args.weights, args.normalize)
        if args.file == "-":
            lines = sys.stdin.read().splitlines()
        else:
            with open(args.file, encoding="utf-8") as handle:
                lines = handle.read().splitlines()
        rows = parse_rows(lines)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.normalize:
        print("normalized weights: " + ", ".join(f"{c.lower()} {_num(w)}" for c, w in zip(CRITERIA, weights)),
              file=sys.stderr)
    print(render_json(rows, weights, args.role) if args.json else render(rows, weights, args.role))
    return 0


if __name__ == "__main__":
    # Windows pipes default to a legacy code page before Python 3.15.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
