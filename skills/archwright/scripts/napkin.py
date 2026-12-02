#!/usr/bin/env python3
"""Napkin-math helpers for capacity and availability estimates.

Usage:
    python3 napkin.py avail 99.95
    python3 napkin.py rps --daily 1e9 [--peak 3]
    python3 napkin.py storage --records-per-day 1e6 --bytes 500 --years 5 [--replication 3]
    python3 napkin.py egress --daily-bytes 2e14 [--peak 3]
    python3 napkin.py servers --peak-rps 7000 --per-server 1000 [--headroom 0.3] [--spare 1]
    python3 napkin.py cache --hit-rate 0.9 --cache-ms 1 --db-ms 20

Every command prints the formula with the inputs substituted, then the result. All outputs are
estimates: label the inputs as assumptions in the design answer. Standard library only.
"""
from __future__ import annotations

import argparse
import math
import sys

SECONDS_PER_DAY = 86_400
MINUTES_PER_MONTH = 30 * 24 * 60
MINUTES_PER_YEAR = 365 * 24 * 60


def _positive(name: str, value: float) -> None:
    if not (isinstance(value, (int, float)) and math.isfinite(value) and value > 0):
        raise ValueError(f"{name} must be a positive number, got {value!r}")


def availability_budget(target_pct: float) -> dict[str, float]:
    """Allowed downtime for an availability target (0 < target_pct < 100)."""
    if not (isinstance(target_pct, (int, float)) and 0 < target_pct < 100):
        raise ValueError(f"target_pct must be between 0 and 100 exclusive, got {target_pct!r}")
    unavailable = (100.0 - target_pct) / 100.0
    return {
        "minutes_per_month": unavailable * MINUTES_PER_MONTH,
        "minutes_per_year": unavailable * MINUTES_PER_YEAR,
    }


def requests_per_second(daily_requests: float, peak_factor: float = 3.0) -> tuple[float, float]:
    """(average, peak) requests per second from a daily total. Both inputs must be positive."""
    _positive("daily_requests", daily_requests)
    _positive("peak_factor", peak_factor)
    average = daily_requests / SECONDS_PER_DAY
    return average, average * peak_factor


def storage_tb(records_per_day: float, bytes_per_record: float, years: float, replication: int = 3) -> dict[str, float]:
    """Raw and replicated storage in decimal TB (1e12 bytes). All inputs must be positive."""
    for name, value in (("records_per_day", records_per_day), ("bytes_per_record", bytes_per_record),
                        ("years", years), ("replication", replication)):
        _positive(name, value)
    raw = records_per_day * bytes_per_record * 365 * years / 1e12
    return {"raw_tb": raw, "replicated_tb": raw * replication}


def egress_gbit_s(daily_bytes_out: float, peak_factor: float = 3.0) -> tuple[float, float]:
    """(average, peak) outbound bandwidth in Gbit/s from daily bytes served."""
    _positive("daily_bytes_out", daily_bytes_out)
    _positive("peak_factor", peak_factor)
    average = daily_bytes_out * 8 / SECONDS_PER_DAY / 1e9
    return average, average * peak_factor


def servers_needed(peak_rps: float, rps_per_server: float, headroom: float = 0.3, spare: int = 1) -> int:
    """Instances for a peak load: ceil(peak / (capacity * (1 - headroom))) + spare."""
    _positive("peak_rps", peak_rps)
    _positive("rps_per_server", rps_per_server)
    if not (0 <= headroom < 1):
        raise ValueError(f"headroom must be in [0, 1), got {headroom!r}")
    if spare < 0:
        raise ValueError(f"spare must be >= 0, got {spare!r}")
    return math.ceil(peak_rps / (rps_per_server * (1 - headroom))) + int(spare)


def cache_avg_latency_ms(hit_rate: float, cache_ms: float, db_ms: float) -> float:
    """Average read time: hit_rate * cache_ms + (1 - hit_rate) * db_ms."""
    if not (isinstance(hit_rate, (int, float)) and 0 <= hit_rate <= 1):
        raise ValueError(f"hit_rate must be in [0, 1], got {hit_rate!r}")
    _positive("cache_ms", cache_ms)
    _positive("db_ms", db_ms)
    return hit_rate * cache_ms + (1 - hit_rate) * db_ms


def chain_availability(parts: list[str]) -> tuple[float, list[str]]:
    """Availability of components in series; "99.9x2" means two redundant copies in parallel.

    Parallel copies fail together only if all fail: 1 - (1 - a)^n (assumes independent failures).
    Series components all must work: product of their availabilities.
    """
    if not parts:
        raise ValueError("give at least one component, e.g. 99.95 or 99.9x2")
    total = 1.0
    steps = []
    for part in parts:
        pct_text, _, copies_text = part.partition("x")
        pct = float(pct_text)
        copies = int(copies_text) if copies_text else 1
        if not 0 < pct <= 100:
            raise ValueError(f"availability must be in (0, 100], got {pct!r}")
        if copies < 1:
            raise ValueError(f"copies must be at least 1, got {copies!r}")
        a = pct / 100
        combined = 1 - (1 - a) ** copies
        steps.append(f"{pct:g}%" if copies == 1 else f"{pct:g}% x{copies} -> {combined * 100:.10g}%")
        total *= combined
    return total * 100, steps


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
        return [f"path = {' x '.join(steps)}",
                f"     = {pct:.4f}% (independent failures assumed)",
                f"downtime: {b['minutes_per_month']:.1f} minutes per 30-day month",
                "a component with one copy on this path is a single point of failure"]
    ms = cache_avg_latency_ms(args.hit_rate, args.cache_ms, args.db_ms)
    return [f"average = {args.hit_rate:g} x {args.cache_ms:g} ms + {1 - args.hit_rate:g} x {args.db_ms:g} ms = {ms:.3f} ms"]


def main(argv=None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse already printed its own "error:" message
        return 2 if exc.code not in (0, None) else 0
    try:
        lines = _run(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
