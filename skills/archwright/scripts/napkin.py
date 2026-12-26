#!/usr/bin/env python3
"""Napkin-math helpers for capacity and availability estimates.

Usage:
    python3 napkin.py avail 99.95
    python3 napkin.py rps --daily 1e9 [--peak 3]
    python3 napkin.py storage --records-per-day 1e6 --bytes 500 --years 5 [--replication 3]
    python3 napkin.py egress --daily-bytes 2e14 [--peak 3]
    python3 napkin.py servers --peak-rps 7000 --per-server 1000 [--headroom 0.3] [--spare 1]
    python3 napkin.py cache --hit-rate 0.9 --cache-ms 1 --db-ms 20
    python3 napkin.py percent --part 23 --whole 100
    python3 napkin.py convert --value 1 --from days --to seconds
    python3 napkin.py growth --start 1000 --rate 0.2 --periods 3
    python3 napkin.py check CALCULATIONS.json [--json]

Every command prints the formula with the inputs substituted, then the result. All outputs are
estimates: label the inputs as assumptions in the design answer.

`check` validates a structured calculation record and is the deterministic boundary for important
numeric claims. JSON shape:

    {"requirement": "N1 100,000 orders/day",
     "assumptions": ["A1 daily volume 100,000", "A2 peak factor 10"],
     "records": [
       {"id": "C1", "quantity": "average order rate", "unit": "orders/s",
        "operation": "rps", "inputs": {"daily": 100000},
        "displayed": {"average": 1.16, "peak": 11.6}}
     ]}

Supported operations: rps, storage, egress, availability, chain, cache, servers, percent, convert,
growth. The validator computes each output from the inputs, compares it with the displayed value,
and reports PASS or FAIL with the formula. Fixed tolerances are 0.05 percentage points for
availability outputs and 0.001 for server counts; other outputs use 5% relative tolerance by
default, overridable with the record's "tolerance". It never reads a validation status supplied by
the author. Exit code 1 means at least one claim failed or the record is malformed. Standard
library only.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from decimal import Decimal, InvalidOperation, ROUND_CEILING

SECONDS_PER_DAY = 86_400
MINUTES_PER_MONTH = 30 * 24 * 60
MINUTES_PER_YEAR = 365 * 24 * 60
TIME_UNITS = {
    "seconds": 1.0,
    "minutes": 60.0,
    "hours": 3_600.0,
    "days": 86_400.0,
}
OPERATION_OUTPUTS = {
    "rps": ("average", "peak"),
    "storage": ("raw_tb", "replicated_tb"),
    "egress": ("average_gbit_s", "peak_gbit_s"),
    "availability": ("minutes_per_month", "minutes_per_year"),
    "chain": ("availability_pct", "minutes_per_month"),
    "cache": ("average_ms",),
    "servers": ("servers",),
    "percent": ("percent",),
    "convert": ("value",),
    "growth": ("final",),
}
OPERATION_INPUTS = {
    "rps": {"daily", "peak_factor"},
    "storage": {"records_per_day", "bytes_per_record", "years", "replication"},
    "egress": {"daily_bytes", "peak_factor"},
    "availability": {"target_pct"},
    "chain": {"parts"},
    "cache": {"hit_rate", "cache_ms", "db_ms"},
    "servers": {"peak_rps", "per_server", "headroom", "spare"},
    "percent": {"part", "whole"},
    "convert": {"value", "from", "to"},
    "growth": {"start", "rate", "periods"},
}
OUTPUT_DIMENSIONS = {
    "average": "rate",
    "peak": "rate",
    "raw_tb": "terabytes",
    "replicated_tb": "terabytes",
    "average_gbit_s": "rate",
    "peak_gbit_s": "rate",
    "minutes_per_month": "minutes",
    "minutes_per_year": "minutes",
    "availability_pct": "percent",
    "average_ms": "milliseconds",
    "servers": "servers",
    "percent": "percent",
    "value": "time",
    "final": "any",
}
_TIME_UNIT_ALIASES = {
    "seconds": {"s", "sec", "secs", "second", "seconds"},
    "minutes": {"m", "min", "mins", "minute", "minutes"},
    "hours": {"h", "hr", "hrs", "hour", "hours"},
    "days": {"d", "day", "days"},
}
_UNIT_PATTERNS = {
    "rate": re.compile(r"/\s*s(?:ec(?:ond)?s?)?\b|\bper\s+sec(?:ond)?\b|\b(?:rps|qps|bps)\b",
                       re.IGNORECASE),
    "terabytes": re.compile(r"\btb\b|\bterabytes?\b|\b10\s*\^?\s*12\s*bytes\b"
                            r"|\b1e12\s*bytes\b", re.IGNORECASE),
    "minutes": re.compile(r"\bmin(?:ute)?s?\b", re.IGNORECASE),
    "percent": re.compile(r"%|\bpercent(?:age)?\b|\bpp\b", re.IGNORECASE),
    "milliseconds": re.compile(r"\bms\b|\bmsecs?\b|\bmilliseconds?\b", re.IGNORECASE),
    "servers": re.compile(r"\bservers?\b|\binstances?\b|\bnodes?\b|\bcount\b", re.IGNORECASE),
}


def _is_number(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _positive(name: str, value: float) -> None:
    if not _is_number(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number, got {value!r}")


def _non_negative(name: str, value: float) -> None:
    if not _is_number(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative number, got {value!r}")


def _dec(value) -> Decimal:
    """Convert a validated int/float to its decimal text form for exact arithmetic."""
    return Decimal(str(value))


def _dec_text(name: str, text: str) -> Decimal:
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number, got {text!r}") from exc
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite number, got {text!r}")
    return value


def _finite_result(name: str, value: Decimal) -> float:
    try:
        result = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(f"{name} result is not finite") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} result is not finite")
    return result


def availability_budget(target_pct: float) -> dict[str, float]:
    """Allowed downtime for an availability target (0 < target_pct < 100)."""
    if not _is_number(target_pct) or not 0 < target_pct < 100:
        raise ValueError(f"target_pct must be between 0 and 100 exclusive, got {target_pct!r}")
    unavailable = (Decimal(100) - _dec(target_pct)) / Decimal(100)
    return {
        "minutes_per_month": _finite_result(
            "minutes_per_month", unavailable * Decimal(MINUTES_PER_MONTH)),
        "minutes_per_year": _finite_result(
            "minutes_per_year", unavailable * Decimal(MINUTES_PER_YEAR)),
    }


def requests_per_second(daily_requests: float, peak_factor: float = 3.0) -> tuple[float, float]:
    """(average, peak) requests per second from a daily total. Both inputs must be positive."""
    _positive("daily_requests", daily_requests)
    _positive("peak_factor", peak_factor)
    average = _dec(daily_requests) / Decimal(SECONDS_PER_DAY)
    peak = average * _dec(peak_factor)
    return (_finite_result("average requests/s", average),
            _finite_result("peak requests/s", peak))


def storage_tb(records_per_day: float, bytes_per_record: float, years: float,
               replication: int = 3) -> dict[str, float]:
    """Raw and replicated storage in decimal TB (1e12 bytes). All inputs must be positive."""
    for name, value in (("records_per_day", records_per_day), ("bytes_per_record", bytes_per_record),
                        ("years", years)):
        _positive(name, value)
    if not isinstance(replication, int) or isinstance(replication, bool) or replication < 1:
        raise ValueError(f"replication must be a positive integer, got {replication!r}")
    raw = (_dec(records_per_day) * _dec(bytes_per_record) * Decimal(365)
           * _dec(years) / Decimal("1e12"))
    replicated = raw * replication
    return {"raw_tb": _finite_result("raw_tb", raw),
            "replicated_tb": _finite_result("replicated_tb", replicated)}


def egress_gbit_s(daily_bytes_out: float, peak_factor: float = 3.0) -> tuple[float, float]:
    """(average, peak) outbound bandwidth in Gbit/s from daily bytes served."""
    _positive("daily_bytes_out", daily_bytes_out)
    _positive("peak_factor", peak_factor)
    average = (_dec(daily_bytes_out) * Decimal(8) / Decimal(SECONDS_PER_DAY)
               / Decimal("1e9"))
    peak = average * _dec(peak_factor)
    return (_finite_result("average egress", average),
            _finite_result("peak egress", peak))


def servers_needed(peak_rps: float, rps_per_server: float, headroom: float = 0.3,
                   spare: int = 1) -> int:
    """Instances for a peak load: ceil(peak / (capacity * (1 - headroom))) + spare."""
    _positive("peak_rps", peak_rps)
    _positive("rps_per_server", rps_per_server)
    if not _is_number(headroom) or not 0 <= headroom < 1:
        raise ValueError(f"headroom must be in [0, 1), got {headroom!r}")
    if not isinstance(spare, int) or isinstance(spare, bool) or spare < 0:
        raise ValueError(f"spare must be a non-negative integer, got {spare!r}")
    capacity = _dec(rps_per_server) * (Decimal(1) - _dec(headroom))
    ratio = _dec(peak_rps) / capacity
    return int(ratio.to_integral_value(rounding=ROUND_CEILING)) + spare


def cache_avg_latency_ms(hit_rate: float, cache_ms: float, db_ms: float) -> float:
    """Average read time: hit_rate * cache_ms + (1 - hit_rate) * db_ms."""
    if not _is_number(hit_rate) or not 0 <= hit_rate <= 1:
        raise ValueError(f"hit_rate must be in [0, 1], got {hit_rate!r}")
    _positive("cache_ms", cache_ms)
    _positive("db_ms", db_ms)
    hit = _dec(hit_rate)
    average = hit * _dec(cache_ms) + (Decimal(1) - hit) * _dec(db_ms)
    return _finite_result("average latency", average)


def chain_availability(parts: list[str]) -> tuple[float, list[str]]:
    """Availability of components in series; "99.9x2" means two redundant copies in parallel.

    Parallel copies fail together only if all fail: 1 - (1 - a)^n (assumes independent failures).
    Series components all must work: product of their availabilities.
    """
    if not parts:
        raise ValueError("give at least one component, e.g. 99.95 or 99.9x2")
    total = Decimal(1)
    steps = []
    for part in parts:
        pct_text, _, copies_text = part.partition("x")
        pct = _dec_text("availability", pct_text)
        if not 0 < pct < 100:
            raise ValueError(f"availability must be in (0, 100), got {pct_text!r}")
        try:
            copies = int(copies_text) if copies_text else 1
        except ValueError as exc:
            raise ValueError(f"copies must be an integer, got {copies_text!r}") from exc
        if copies < 1:
            raise ValueError(f"copies must be at least 1, got {copies!r}")
        a = pct / Decimal(100)
        combined = Decimal(1) - (Decimal(1) - a) ** copies
        if copies == 1:
            steps.append(f"{pct:g}%")
        else:
            steps.append(f"{pct:g}% x{copies} -> {combined * 100:.10g}%")
        total *= combined
    result = _finite_result("chain availability", total * Decimal(100))
    if not 0 < result < 100:
        raise ValueError("chain availability is too close to 0% or 100% to print as a distinct "
                         "float; use fewer nines or fewer components so the result is representable")
    return result, steps


def percent(part: float, whole: float) -> float:
    """percentage that part is of whole: part / whole * 100. Whole must be positive."""
    if not _is_number(part):
        raise ValueError(f"part must be a finite number, got {part!r}")
    _positive("whole", whole)
    return _finite_result("percent", _dec(part) / _dec(whole) * Decimal(100))


def convert_time(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a non-negative value between seconds, minutes, hours, and days."""
    _non_negative("value", value)
    if from_unit not in TIME_UNITS:
        raise ValueError(f"unknown time unit {from_unit!r}; choose from {', '.join(TIME_UNITS)}")
    if to_unit not in TIME_UNITS:
        raise ValueError(f"unknown time unit {to_unit!r}; choose from {', '.join(TIME_UNITS)}")
    result = (_dec(value) * _dec(TIME_UNITS[from_unit]) / _dec(TIME_UNITS[to_unit]))
    return _finite_result("converted time", result)


def growth(start: float, rate: float, periods: float) -> float:
    """Compound growth: start x (1 + rate)^periods. Rate is a fraction, not a percent."""
    _positive("start", start)
    if not _is_number(rate) or rate <= -1:
        raise ValueError(f"rate must be a finite fraction greater than -1, got {rate!r}")
    if not _is_number(periods) or periods < 0:
        raise ValueError(f"periods must be a finite number >= 0, got {periods!r}")
    try:
        result = start * (1 + rate) ** periods
    except (OverflowError, ValueError) as exc:
        raise ValueError("growth result is not finite") from exc
    if not math.isfinite(result):
        raise ValueError("growth result is not finite")
    return result


def _finite(name: str, value) -> float:
    if not (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _inputs_dict(record: dict) -> dict:
    inputs = record.get("inputs")
    if not isinstance(inputs, dict) or not inputs:
        raise ValueError("record needs a non-empty 'inputs' object")
    return inputs


def compute_record(operation: str, inputs: dict) -> tuple[dict[str, float], str]:
    """Compute an operation's outputs and a formula string from its structured inputs."""
    if operation not in OPERATION_OUTPUTS:
        raise ValueError(f"unknown operation {operation!r}; choose from {', '.join(OPERATION_OUTPUTS)}")
    unknown = sorted(set(inputs) - OPERATION_INPUTS[operation])
    if unknown:
        raise ValueError(f"unknown inputs for {operation}: {', '.join(map(str, unknown))}; "
                         f"allowed keys are {', '.join(sorted(OPERATION_INPUTS[operation]))}")
    if operation == "rps":
        daily = _finite("inputs.daily", inputs.get("daily"))
        peak = _finite("inputs.peak_factor", inputs.get("peak_factor", 3.0))
        avg, top = requests_per_second(daily, peak)
        return ({"average": avg, "peak": top},
                f"{daily:g} requests/day / {SECONDS_PER_DAY} s = {avg:.6g}/s, "
                f"peak x {peak:g} = {top:.6g}/s")
    if operation == "storage":
        records = _finite("inputs.records_per_day", inputs.get("records_per_day"))
        size = _finite("inputs.bytes_per_record", inputs.get("bytes_per_record"))
        years = _finite("inputs.years", inputs.get("years"))
        replication = inputs.get("replication", 3)
        result = storage_tb(records, size, years, replication)
        return (result, f"{records:g}/day x {size:g} B x 365 x {years:g} yr / 1e12 = "
                        f"{result['raw_tb']:.6g} TB raw; x {replication} = {result['replicated_tb']:.6g} TB")
    if operation == "egress":
        daily = _finite("inputs.daily_bytes", inputs.get("daily_bytes"))
        peak = _finite("inputs.peak_factor", inputs.get("peak_factor", 3.0))
        avg, top = egress_gbit_s(daily, peak)
        return ({"average_gbit_s": avg, "peak_gbit_s": top},
                f"{daily:g} B/day x 8 / {SECONDS_PER_DAY} s / 1e9 = {avg:.6g} Gbit/s; "
                f"peak x {peak:g} = {top:.6g} Gbit/s")
    if operation == "availability":
        target = _finite("inputs.target_pct", inputs.get("target_pct"))
        b = availability_budget(target)
        return (b, f"({100 - target:g} / 100) of period: {b['minutes_per_month']:.6g} min/month, "
                   f"{b['minutes_per_year']:.6g} min/year")
    if operation == "chain":
        parts = inputs.get("parts")
        if not isinstance(parts, list) or not parts or not all(isinstance(p, str) for p in parts):
            raise ValueError("inputs.parts must be a non-empty list of strings such as 99.9x2")
        pct, _steps = chain_availability(parts)
        b = availability_budget(pct)
        return ({"availability_pct": pct, "minutes_per_month": b["minutes_per_month"]},
                f"series/parallel product of {', '.join(parts)} = {pct:.6g}%, "
                f"{b['minutes_per_month']:.6g} min/month")
    if operation == "cache":
        hit = _finite("inputs.hit_rate", inputs.get("hit_rate"))
        cache_ms = _finite("inputs.cache_ms", inputs.get("cache_ms"))
        db_ms = _finite("inputs.db_ms", inputs.get("db_ms"))
        ms = cache_avg_latency_ms(hit, cache_ms, db_ms)
        return ({"average_ms": ms},
                f"{hit:g} x {cache_ms:g} ms + {1 - hit:g} x {db_ms:g} ms = {ms:.6g} ms")
    if operation == "servers":
        peak = _finite("inputs.peak_rps", inputs.get("peak_rps"))
        per = _finite("inputs.per_server", inputs.get("per_server"))
        headroom = _finite("inputs.headroom", inputs.get("headroom", 0.3))
        spare = inputs.get("spare", 1)
        if isinstance(spare, bool) or not isinstance(spare, int) or spare < 0:
            raise ValueError(f"inputs.spare must be a non-negative integer, got {spare!r}")
        n = servers_needed(peak, per, headroom, spare)
        return ({"servers": float(n)},
                f"ceil({peak:g} / ({per:g} x (1 - {headroom:g}))) + {spare} = {n}")
    if operation == "percent":
        part = _finite("inputs.part", inputs.get("part"))
        whole = _finite("inputs.whole", inputs.get("whole"))
        pct = percent(part, whole)
        return ({"percent": pct}, f"{part:g} / {whole:g} x 100 = {pct:.6g}%")
    if operation == "convert":
        value = _finite("inputs.value", inputs.get("value"))
        from_unit = inputs.get("from")
        to_unit = inputs.get("to")
        if not isinstance(from_unit, str) or not isinstance(to_unit, str):
            raise ValueError("inputs.from and inputs.to must be time unit names")
        converted = convert_time(value, from_unit, to_unit)
        return ({"value": converted},
                f"{value:g} {from_unit} x {TIME_UNITS[from_unit]:g} / {TIME_UNITS[to_unit]:g} = "
                f"{converted:.6g} {to_unit}")
    start = _finite("inputs.start", inputs.get("start"))
    rate = _finite("inputs.rate", inputs.get("rate"))
    periods = _finite("inputs.periods", inputs.get("periods"))
    final = growth(start, rate, periods)
    return ({"final": final},
            f"{start:g} x (1 + {rate:g})^{periods:g} = {final:.6g}")


def _number_out(value: float) -> float:
    return float(f"{value:.6g}")


def _allowed_difference(actual: float, key: str, tolerance: float) -> float:
    """Tolerance by output kind. Availability is compared in percentage points, not relatively:
    5% of 99.99 would accept 95%, which defeats the check. Other outputs use a relative tolerance
    (5% by default unless overridden) plus tiny float noise, never a broad absolute floor that
    would accept a small displayed value many times larger than the computed one."""
    if key in ("availability_pct",):
        return 0.05
    if key in ("servers",):
        return 0.001
    return abs(actual) * tolerance + 1e-9


def _unit_matches(unit: str, output_key: str, operation: str,
                  inputs: dict) -> bool:
    """Check the record's declared unit text against an output's dimension.

    The check is intentionally lexical: it rejects obvious dimension mismatches (for example a
    rate labelled GB) while allowing different names for a unit such as orders/s or requests per
    second. Growth preserves whatever unit its start value had, so its unit cannot be checked here.
    """
    dimension = OUTPUT_DIMENSIONS[output_key]
    if dimension == "any":
        return True
    if dimension == "time":
        to_unit = inputs.get("to")
        aliases = _TIME_UNIT_ALIASES.get(to_unit, set())
        return unit.strip().lower() in aliases
    pattern = _UNIT_PATTERNS[dimension]
    return pattern.search(unit) is not None


def validate_records(data: dict) -> dict:
    """Validate a calculation record. Returns a structured report with PASS/FAIL per claim."""
    if not isinstance(data, dict):
        raise ValueError("record must be a JSON object")
    allowed_top = {"requirement", "assumptions", "records"}
    extra_top = sorted(set(data) - allowed_top)
    if extra_top:
        raise ValueError(f"unknown top-level field(s): {', '.join(map(str, extra_top))}; "
                         f"allowed keys are {', '.join(sorted(allowed_top))}")
    requirement = data.get("requirement")
    if not isinstance(requirement, str) or not requirement.strip():
        raise ValueError("record needs a non-empty 'requirement' string")
    assumptions = data.get("assumptions", [])
    if not isinstance(assumptions, list) or not all(isinstance(a, str) for a in assumptions):
        raise ValueError("'assumptions' must be a list of strings")
    records = data.get("records")
    if not isinstance(records, list) or not records:
        raise ValueError("record needs a non-empty 'records' list")
    allowed_record = {"id", "quantity", "unit", "operation", "inputs", "displayed", "tolerance"}
    seen: set[str] = set()
    results = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"records[{index}] must be an object")
        extra_record = sorted(set(record) - allowed_record)
        if extra_record:
            raise ValueError(f"records[{index}] unknown field(s): {', '.join(map(str, extra_record))}; "
                             f"allowed keys are {', '.join(sorted(allowed_record))}")
        ident = record.get("id")
        if not isinstance(ident, str) or not ident.strip():
            raise ValueError(f"records[{index}] needs a non-empty string 'id'")
        ident = ident.strip()
        if ident in seen:
            raise ValueError(f"record id {ident!r} must be unique text")
        seen.add(ident)
        quantity = record.get("quantity")
        unit = record.get("unit")
        operation = record.get("operation")
        if not isinstance(quantity, str) or not quantity.strip():
            raise ValueError(f"{ident}: needs a 'quantity' string")
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError(f"{ident}: needs a 'unit' string")
        if not isinstance(operation, str):
            raise ValueError(f"{ident}: needs an 'operation' string")
        displayed = record.get("displayed")
        if not isinstance(displayed, dict) or not displayed:
            raise ValueError(f"{ident}: needs a non-empty 'displayed' object")
        tolerance = record.get("tolerance", 0.05)
        tolerance = _finite(f"{ident}.tolerance", tolerance)
        if not 0 <= tolerance <= 1:
            raise ValueError(f"{ident}: tolerance must be between 0 and 1")
        inputs = _inputs_dict(record)
        computed, formula = compute_record(operation, inputs)
        expected_keys = set(OPERATION_OUTPUTS[operation])
        unknown_displayed = sorted(set(displayed) - expected_keys)
        if unknown_displayed:
            key = unknown_displayed[0]
            raise ValueError(f"{ident}: unknown displayed key {key!r} for {operation}; "
                             f"choose from {', '.join(sorted(expected_keys))}")
        if not any(_unit_matches(unit, key, operation, inputs) for key in displayed):
            expected = ", ".join(
                f"{key} ({OUTPUT_DIMENSIONS[key]})" for key in sorted(displayed))
            raise ValueError(f"{ident}: unit {unit!r} does not match any displayed output "
                             f"({expected}) for {operation}")
        for key, shown in displayed.items():
            shown_value = _finite(f"{ident}.displayed.{key}", shown)
            actual = computed[key]
            allowed = _allowed_difference(actual, key, tolerance)
            ok = abs(actual - shown_value) <= allowed
            results.append({
                "id": ident,
                "requirement": requirement,
                "assumptions": assumptions,
                "quantity": quantity,
                "unit": unit,
                "operation": operation,
                "inputs": inputs,
                "output": key,
                "formula": formula,
                "computed": _number_out(actual),
                "displayed": shown_value,
                "status": "PASS" if ok else "FAIL",
                "difference": _number_out(shown_value - actual),
            })
    return {"requirement": requirement, "assumptions": assumptions, "results": results,
            "ok": all(r["status"] == "PASS" for r in results)}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Napkin-math helpers (estimates, not measurements).")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("avail", help="downtime budget for an availability target in percent")
    p.add_argument("target", type=float)
    p = sub.add_parser("rps", help="average and peak requests per second")
    p.add_argument("--daily", type=float, required=True, help="requests per day")
    p.add_argument("--peak", type=float, default=3.0, help="peak factor (default 3)")
    p = sub.add_parser("storage", help="storage growth in TB")
    p.add_argument("--records-per-day", type=float, required=True)
    p.add_argument("--bytes", type=float, required=True, help="bytes per record")
    p.add_argument("--years", type=float, required=True)
    p.add_argument("--replication", type=int, default=3)
    p = sub.add_parser("egress", help="outbound bandwidth in Gbit/s")
    p.add_argument("--daily-bytes", type=float, required=True)
    p.add_argument("--peak", type=float, default=3.0)
    p = sub.add_parser("servers", help="instances needed for a peak load")
    p.add_argument("--peak-rps", type=float, required=True)
    p.add_argument("--per-server", type=float, required=True, help="load-tested requests/s per instance")
    p.add_argument("--headroom", type=float, default=0.3)
    p.add_argument("--spare", type=int, default=1)
    p = sub.add_parser("chain", help="availability of a request path; 99.9x2 = two redundant copies")
    p.add_argument("parts", nargs="+", help="per-component availability in percent, optional xN copies")
    p = sub.add_parser("cache", help="average read latency with a cache")
    p.add_argument("--hit-rate", type=float, required=True)
    p.add_argument("--cache-ms", type=float, required=True)
    p.add_argument("--db-ms", type=float, required=True)
    p = sub.add_parser("percent", help="percentage part / whole x 100")
    p.add_argument("--part", type=float, required=True)
    p.add_argument("--whole", type=float, required=True)
    p = sub.add_parser("convert", help="convert a value between seconds, minutes, hours, days")
    p.add_argument("--value", type=float, required=True)
    p.add_argument("--from", dest="from_unit", choices=sorted(TIME_UNITS), required=True)
    p.add_argument("--to", dest="to_unit", choices=sorted(TIME_UNITS), required=True)
    p = sub.add_parser("growth", help="compound growth")
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--rate", type=float, required=True, help="fraction per period, e.g. 0.2")
    p.add_argument("--periods", type=float, required=True)
    p = sub.add_parser("check", help="validate a structured calculation record (JSON)")
    p.add_argument("file", nargs="?", default="-")
    p.add_argument("--json", action="store_true", help="emit the full structured validation report")
    return parser


def _run(args: argparse.Namespace) -> list[str]:
    if args.command == "avail":
        b = availability_budget(args.target)
        return [f"downtime budget = (100 - {args.target}) % of the period",
                f"  per 30-day month: {b['minutes_per_month']:.1f} minutes",
                f"  per 365-day year: {b['minutes_per_year']:.1f} minutes ({b['minutes_per_year'] / 60:.2f} hours)"]
    if args.command == "rps":
        avg, peak = requests_per_second(args.daily, args.peak)
        return [f"average = {args.daily:g} requests/day / {SECONDS_PER_DAY} s = {avg:,.1f} requests/s",
                f"peak    = average x {args.peak:g} = {peak:,.1f} requests/s"]
    if args.command == "storage":
        s = storage_tb(args.records_per_day, args.bytes, args.years, args.replication)
        return [f"raw        = {args.records_per_day:g}/day x {args.bytes:g} B x 365 x {args.years:g} yr = {s['raw_tb']:,.2f} TB",
                f"replicated = raw x {args.replication} = {s['replicated_tb']:,.2f} TB"]
    if args.command == "egress":
        avg, peak = egress_gbit_s(args.daily_bytes, args.peak)
        return [f"average = {args.daily_bytes:g} B/day x 8 / {SECONDS_PER_DAY} s = {avg:,.3f} Gbit/s",
                f"peak    = average x {args.peak:g} = {peak:,.3f} Gbit/s"]
    if args.command == "servers":
        n = servers_needed(args.peak_rps, args.per_server, args.headroom, args.spare)
        return [f"servers = ceil({args.peak_rps:g} / ({args.per_server:g} x (1 - {args.headroom:g}))) + {args.spare} spare = {n}"]
    if args.command == "chain":
        pct, steps = chain_availability(args.parts)
        b = availability_budget(pct)
        lines = [f"path = {' x '.join(steps)}",
                 f"     = {pct:.4f}% (independent failures assumed)",
                 f"downtime: {b['minutes_per_month']:.1f} minutes per 30-day month"]
        single_copy = any(
            (int(part.partition("x")[2]) if part.partition("x")[2] else 1) == 1
            for part in args.parts
        )
        if single_copy:
            lines.append("a component with one copy on this path is a single point of failure")
        else:
            lines.append("every component has at least two copies; no single-copy component on this path")
        return lines
    if args.command == "percent":
        pct = percent(args.part, args.whole)
        return [f"percent = {args.part:g} / {args.whole:g} x 100 = {pct:.4f}%"]
    if args.command == "convert":
        value = convert_time(args.value, args.from_unit, args.to_unit)
        return [f"{args.value:g} {args.from_unit} x {TIME_UNITS[args.from_unit]:g} / "
                f"{TIME_UNITS[args.to_unit]:g} = {value:.6g} {args.to_unit}"]
    if args.command == "growth":
        final = growth(args.start, args.rate, args.periods)
        return [f"final = {args.start:g} x (1 + {args.rate:g})^{args.periods:g} = {final:.6g}"]
    ms = cache_avg_latency_ms(args.hit_rate, args.cache_ms, args.db_ms)
    return [f"average = {args.hit_rate:g} x {args.cache_ms:g} ms + {1 - args.hit_rate:g} x {args.db_ms:g} ms = {ms:.3f} ms"]


def _run_check(args: argparse.Namespace) -> int:
    try:
        if args.file == "-":
            raw = sys.stdin.read()
        else:
            with open(args.file, encoding="utf-8") as handle:
                raw = handle.read()
        data = json.loads(raw)
        report = validate_records(data)
    except (OSError, ValueError) as exc:  # json.JSONDecodeError is a ValueError
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for result in report["results"]:
            print(f"{result['id']} {result['status']} {result['quantity']} ({result['unit']}): "
                  f"computed {result['computed']:g}, displayed {result['displayed']:g}; "
                  f"{result['formula']}")
        print("ok: every displayed value matches its inputs" if report["ok"] else
              "FAILED: at least one displayed value does not match its inputs")
    return 0 if report["ok"] else 1


def main(argv=None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse already printed its own "error:" message
        return 2 if exc.code not in (0, None) else 0
    if args.command == "check":
        return _run_check(args)
    try:
        lines = _run(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    # Windows pipes default to a legacy code page before Python 3.15.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
