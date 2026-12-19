#!/usr/bin/env python3
"""Score agreement metrics and adjudication for blinded evals.

Usage:
    python3 tools/agreement.py metrics SCORES.json [--weights none|linear|quadratic]
                                 [--alpha-metric nominal|interval] [--json]
    python3 tools/agreement.py disagreements SCORES.json [--json]
    python3 tools/agreement.py finalize SCORES.json ADJUDICATION.json [--out FINAL.json] [--json]

SCORES.json is either {"rubric_version": "2.0", "scores": [...]} or a CSV with columns
scorer,case_id,dimension,score,evidence. Each item (case_id, dimension) is scored by two or
more independent scorers. Scores below 4 require non-empty evidence. JSON input must declare the
current rubric version; CSV input is accepted for metrics/disagreements but cannot be finalized
because it does not carry a rubric version. Cohen's kappa needs exactly two scorers (complete
pairs are used); Krippendorff's alpha supports any number of scorers and missing ratings.

ADJUDICATION.json:
    {"rubric_version": "2.0", "adjudicator": "name",
     "decisions": [{"case_id": "C-...", "dimension": "correctness",
                    "final_score": 3, "reason": "..."}]}

`finalize` requires a decision for every disagreement and rejects decisions on items that already
agree. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict

WEIGHT_CHOICES = ("none", "linear", "quadratic")
ALPHA_METRICS = ("nominal", "interval")
RUBRIC_MIN = 0
RUBRIC_MAX = 4
RUBRIC_VERSION = "2.0"
RUBRIC_CATEGORIES = tuple(range(RUBRIC_MIN, RUBRIC_MAX + 1))


def _clean_number(value) -> int | float:
    if isinstance(value, bool):
        raise ValueError(f"score must be a number, got {value!r}")
    if isinstance(value, str):
        try:
            value = float(value) if any(c in value for c in ".eE") else int(value)
        except ValueError as exc:
            raise ValueError(f"score must be a number, got {value!r}") from exc
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"score must be a finite number, got {value!r}")
    return value


def _rubric_score(value) -> int:
    number = _clean_number(value)
    if isinstance(number, float):
        if not number.is_integer():
            raise ValueError(f"score must be an integer from {RUBRIC_MIN} to {RUBRIC_MAX}, got {value!r}")
        number = int(number)
    if not RUBRIC_MIN <= number <= RUBRIC_MAX:
        raise ValueError(f"score must be from {RUBRIC_MIN} to {RUBRIC_MAX}, got {value!r}")
    return number


def _identity(item: dict, key: str, index: int) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"score record {index} needs non-empty string {key}")
    return value.strip()


def load_scores(path: str) -> dict:
    """Load JSON or CSV scores and validate records."""
    if path.lower().endswith(".csv"):
        with open(path, encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            required = {"scorer", "case_id", "dimension", "score", "evidence"}
            if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
                raise ValueError(f"{path} needs columns {', '.join(sorted(required))}")
            raw_scores = list(reader)
            data = {"scores": raw_scores, "rubric_version": ""}
    else:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get("scores"), list):
            raise ValueError(f"{path} needs a JSON object with a 'scores' list")
        version = data.get("rubric_version")
        if version != RUBRIC_VERSION:
            raise ValueError(f"{path} needs rubric_version {RUBRIC_VERSION!r}, got {version!r}")
        raw_scores = data["scores"]
    records = []
    seen = set()
    for index, item in enumerate(raw_scores):
        if not isinstance(item, dict):
            raise ValueError(f"score record {index} must be an object")
        scorer = _identity(item, "scorer", index)
        case_id = _identity(item, "case_id", index)
        dimension = _identity(item, "dimension", index)
        key = (scorer, case_id, dimension)
        if key in seen:
            raise ValueError(f"duplicate score for {key}")
        seen.add(key)
        try:
            score = _rubric_score(item.get("score"))
        except ValueError as exc:
            raise ValueError(f"score record {index}: {exc}") from exc
        evidence = item.get("evidence")
        evidence_text = "" if evidence is None else str(evidence).strip()
        if score < RUBRIC_MAX and not evidence_text:
            raise ValueError(
                f"score record {index}: score {score} is below {RUBRIC_MAX} and needs evidence")
        record = {"scorer": scorer, "case_id": case_id, "dimension": dimension, "score": score}
        if evidence_text:
            record["evidence"] = evidence_text
        records.append(record)
    if not records:
        raise ValueError("no scores in input")
    return {"rubric_version": data.get("rubric_version", ""), "scores": records}


def group_items(records: list[dict]) -> dict[tuple[str, str], dict[str, int]]:
    grouped: dict[tuple[str, str], dict[str, int]] = defaultdict(dict)
    for record in records:
        grouped[(record["case_id"], record["dimension"])][record["scorer"]] = _rubric_score(record["score"])
    return dict(grouped)


def _weight(a, b, categories: tuple[int, ...], weights: str) -> float:
    if a == b:
        return 0.0
    if weights == "none":
        return 1.0
    span = len(categories) - 1
    if span <= 0:
        return 1.0
    distance = abs(categories.index(a) - categories.index(b)) / span
    return distance if weights == "linear" else distance * distance


def cohen_kappa(records: list[dict], weights: str = "linear") -> dict:
    """Cohen's kappa for exactly two scorers, using items both scored.

    Weighted kappa uses the fixed rubric scale 0-4, not only the observed categories; otherwise a
    missing middle category would change the distance between ratings such as 0 and 4.
    """
    if weights not in WEIGHT_CHOICES:
        raise ValueError(f"weights must be one of {', '.join(WEIGHT_CHOICES)}")
    grouped = group_items(records)
    scorers = sorted({r["scorer"] for r in records})
    if len(scorers) != 2:
        raise ValueError(f"Cohen's kappa needs exactly two scorers, got {len(scorers)}")
    first, second = scorers
    pairs = []
    missing = 0
    for key in sorted(grouped):
        ratings = grouped[key]
        if first in ratings and second in ratings:
            pairs.append((ratings[first], ratings[second]))
        else:
            missing += 1
    if not pairs:
        raise ValueError("no items scored by both raters")
    categories = RUBRIC_CATEGORIES
    n = len(pairs)
    first_values = [a for a, _ in pairs]
    second_values = [b for _, b in pairs]
    do = sum(_weight(a, b, categories, weights) for a, b in pairs) / n
    de = 0.0
    for a in categories:
        pa = first_values.count(a) / n
        for b in categories:
            pb = second_values.count(b) / n
            de += pa * pb * _weight(a, b, categories, weights)
    if de == 0:
        kappa = 1.0 if do == 0 else 0.0
        note = "expected disagreement is zero"
    else:
        kappa = 1.0 - do / de
        note = ""
    return {
        "scorers": scorers,
        "n_pairs": n,
        "missing_items": missing,
        "observed_disagreement": round(do, 8),
        "expected_disagreement": round(de, 8),
        "kappa": round(kappa, 8),
        "percent_agreement": round(100 * sum(a == b for a, b in pairs) / n, 4),
        "weights": weights,
        "note": note,
    }


def krippendorff_alpha(units: list[list[int | float]], metric: str = "interval") -> dict:
    """Krippendorff's alpha for units of rating lists (missing ratings omitted).

    `metric` is nominal or interval. Singleton units are dropped as unpairable.
    """
    if metric not in ALPHA_METRICS:
        raise ValueError(f"metric must be one of {', '.join(ALPHA_METRICS)}")
    normalized_units = [[_rubric_score(value) for value in unit] for unit in units]
    included = [unit for unit in normalized_units if len(unit) >= 2]
    unpairable = len(units) - len(included)
    if not included:
        raise ValueError("Krippendorff's alpha needs at least one unit with two or more ratings")
    total_values = sum(len(unit) for unit in included)

    def delta(a, b) -> float:
        if a == b:
            return 0.0
        if metric == "nominal":
            return 1.0
        return (a - b) ** 2

    do_terms = 0.0
    for unit in included:
        m = len(unit)
        ordered = sum(delta(unit[i], unit[j]) for i in range(m) for j in range(m) if i != j)
        do_terms += ordered / (m - 1)
    do = do_terms / total_values

    counts: dict = defaultdict(int)
    for unit in included:
        for value in unit:
            counts[value] += 1
    de_numerator = 0.0
    for a, count_a in counts.items():
        for b, count_b in counts.items():
            de_numerator += count_a * count_b * delta(a, b)
    de = de_numerator / (total_values * (total_values - 1))
    if de == 0:
        alpha = 1.0 if do == 0 else 0.0
        note = "expected disagreement is zero"
    else:
        alpha = 1.0 - do / de
        note = ""

    pair_total = 0
    pair_agree = 0
    for unit in included:
        for i in range(len(unit)):
            for j in range(i + 1, len(unit)):
                pair_total += 1
                if unit[i] == unit[j]:
                    pair_agree += 1
    return {
        "n_units": len(included),
        "unpairable_units": unpairable,
        "n_values": total_values,
        "observed_disagreement": round(do, 8),
        "expected_disagreement": round(de, 8),
        "alpha": round(alpha, 8),
        "percent_agreement": round(100 * pair_agree / pair_total, 4) if pair_total else 0.0,
        "pair_count": pair_total,
        "metric": metric,
        "note": note,
    }


def report(records: list[dict], weights: str = "linear", alpha_metric: str = "interval") -> dict:
    """Compute overall and per-dimension agreement."""
    grouped = group_items(records)
    dimensions = sorted({record["dimension"] for record in records})
    overall_units = [list(grouped[key].values()) for key in sorted(grouped)]
    result = {
        "n_items": len(grouped),
        "n_scorers": len({record["scorer"] for record in records}),
        "alpha_overall": krippendorff_alpha(overall_units, alpha_metric),
        "by_dimension": {},
    }
    try:
        result["kappa_overall"] = cohen_kappa(records, weights)
    except ValueError as exc:
        result["kappa_overall"] = {"error": str(exc)}
    for dimension in dimensions:
        dim_records = [r for r in records if r["dimension"] == dimension]
        dim_grouped = group_items(dim_records)
        unit_list = [list(dim_grouped[key].values()) for key in sorted(dim_grouped)]
        entry = {
            "n_items": len(dim_grouped),
            "alpha": krippendorff_alpha(unit_list, alpha_metric),
        }
        try:
            entry["kappa"] = cohen_kappa(dim_records, weights)
        except ValueError as exc:
            entry["kappa"] = {"error": str(exc)}
        result["by_dimension"][dimension] = entry
    return result


def disagreements(records: list[dict]) -> list[dict]:
    """List items whose scorers disagree, with original scores and evidence."""
    grouped = group_items(records)
    evidence = {(r["case_id"], r["dimension"], r["scorer"]): r.get("evidence", "")
                for r in records}
    found = []
    for (case_id, dimension), ratings in sorted(grouped.items()):
        if len(set(ratings.values())) > 1:
            found.append({
                "case_id": case_id,
                "dimension": dimension,
                "scores": dict(sorted(ratings.items())),
                "spread": max(ratings.values()) - min(ratings.values()),
                "evidence": {scorer: evidence.get((case_id, dimension, scorer), "")
                             for scorer in sorted(ratings)},
            })
    return found


def finalize(records: list[dict], adjudication: dict,
             source_rubric_version: str | None = None) -> dict:
    """Validate adjudication and produce final per-item scores with reasons."""
    if not isinstance(adjudication, dict) or not isinstance(adjudication.get("decisions"), list):
        raise ValueError("adjudication needs a 'decisions' list")
    adjudication_version = adjudication.get("rubric_version")
    if not isinstance(adjudication_version, str) or not adjudication_version.strip():
        raise ValueError("adjudication needs a non-empty rubric_version")
    version = adjudication_version.strip()
    expected_version = RUBRIC_VERSION if source_rubric_version is None else source_rubric_version
    if not isinstance(expected_version, str) or not expected_version.strip():
        raise ValueError("score file needs a non-empty rubric_version")
    if version != expected_version.strip():
        raise ValueError(
            f"adjudication rubric_version {version!r} != score file {expected_version.strip()!r}")
    adjudicator = adjudication.get("adjudicator")
    if not isinstance(adjudicator, str) or not adjudicator.strip():
        raise ValueError("adjudication needs a non-empty adjudicator")
    adjudicator = adjudicator.strip()

    grouped = group_items(records)
    decided: dict[tuple[str, str], dict] = {}
    for index, decision in enumerate(adjudication["decisions"]):
        if not isinstance(decision, dict):
            raise ValueError(f"decision {index} must be an object")
        case_id = decision.get("case_id")
        dimension = decision.get("dimension")
        if not isinstance(case_id, str) or not case_id.strip() \
                or not isinstance(dimension, str) or not dimension.strip():
            raise ValueError(f"decision {index} needs non-empty string case_id and dimension")
        key = (case_id.strip(), dimension.strip())
        if key in decided:
            raise ValueError(f"duplicate adjudication for {key}")
        if key not in grouped:
            raise ValueError(f"adjudication for unknown item {key}")
        if len(set(grouped[key].values())) <= 1:
            raise ValueError(f"{key} already agrees; no adjudication needed")
        final_score = _rubric_score(decision.get("final_score"))
        reason = decision.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"adjudication for {key} needs a non-empty reason")
        decided[key] = {"final_score": final_score, "reason": reason.strip()}

    final_items = []
    dimension_scores: dict[str, list[int]] = defaultdict(list)
    adjudicated_count = 0
    for key in sorted(grouped):
        ratings = grouped[key]
        if len(set(ratings.values())) > 1:
            if key not in decided:
                raise ValueError(f"missing adjudication for disagreement {key}")
            chosen = decided[key]["final_score"]
            reason = decided[key]["reason"]
            was_adjudicated = True
            adjudicated_count += 1
        else:
            chosen = next(iter(ratings.values()))
            reason = ""
            was_adjudicated = False
        dimension_scores[key[1]].append(chosen)
        final_items.append({
            "case_id": key[0],
            "dimension": key[1],
            "original_scores": dict(sorted(ratings.items())),
            "final_score": chosen,
            "adjudicated": was_adjudicated,
            "reason": reason,
        })
    summary = {
        "n_items": len(final_items),
        "n_disagreements_adjudicated": adjudicated_count,
        "dimension_means": {
            dimension: round(sum(values) / len(values), 4)
            for dimension, values in sorted(dimension_scores.items())
        },
        "adjudicator": adjudicator,
    }
    return {
        "rubric_version": version,
        "agreement": report(records),
        "summary": summary,
        "items": final_items,
    }


def _print_metrics(result: dict) -> None:
    print(f"items: {result['n_items']}, scorers: {result['n_scorers']}")
    kappa = result["kappa_overall"]
    if "error" in kappa:
        print(f"Cohen's kappa: unavailable ({kappa['error']})")
    else:
        print(f"Cohen's kappa ({kappa['weights']}): {kappa['kappa']:.4f} "
              f"[agreement {kappa['percent_agreement']:.1f}%, n={kappa['n_pairs']}]")
    alpha = result["alpha_overall"]
    print(f"Krippendorff's alpha ({alpha['metric']}): {alpha['alpha']:.4f} "
          f"[agreement {alpha['percent_agreement']:.1f}%, units={alpha['n_units']}]")
    for dimension, entry in result["by_dimension"].items():
        dim_kappa = entry["kappa"]
        kappa_text = ("n/a" if "error" in dim_kappa else f"{dim_kappa['kappa']:.4f}")
        print(f"  {dimension:24} kappa {kappa_text:>8}  alpha {entry['alpha']['alpha']:.4f}  "
              f"items {entry['n_items']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("metrics")
    p.add_argument("scores")
    p.add_argument("--weights", choices=WEIGHT_CHOICES, default="linear")
    p.add_argument("--alpha-metric", choices=ALPHA_METRICS, default="interval")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("disagreements")
    p.add_argument("scores")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("finalize")
    p.add_argument("scores")
    p.add_argument("adjudication")
    p.add_argument("--out")
    p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = load_scores(args.scores)
        if args.command == "metrics":
            result = report(data["scores"], args.weights, args.alpha_metric)
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                _print_metrics(result)
            return 0
        if args.command == "disagreements":
            found = disagreements(data["scores"])
            if args.json:
                print(json.dumps({"disagreements": found}, indent=2, sort_keys=True))
            else:
                if not found:
                    print("no disagreements")
                for item in found:
                    scores_text = ", ".join(f"{s}={v:g}" for s, v in item["scores"].items())
                    print(f"{item['case_id']} {item['dimension']}: {scores_text} "
                          f"(spread {item['spread']:g})")
            return 0
        with open(args.adjudication, encoding="utf-8") as handle:
            adjudication = json.load(handle)
        result = finalize(data["scores"], adjudication, data.get("rubric_version", ""))
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                json.dump(result, handle, indent=2, sort_keys=True)
                handle.write("\n")
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            summary = result["summary"]
            print(f"final items {summary['n_items']}, adjudicated {summary['n_disagreements_adjudicated']}")
            print("dimension means: " + ", ".join(
                f"{k}={v:g}" for k, v in summary["dimension_means"].items()))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
