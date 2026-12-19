#!/usr/bin/env python3
"""Create blinded scoring packets from saved eval outputs.

Usage:
    python3 tools/blind_packets.py --output evals/packets/p1 --seed audit-1 FILE [FILE ...]

Each input answer is stripped of its metadata header and saved under an opaque packet id. The
public `packet.json` contains only the scenario prompt (under an opaque case id), an opaque answer
path, and the packet id. It does not publish the seed or answer hashes, so the mapping back to
scenario, agent, variant, and run cannot be reconstructed from the packet alone. That mapping lives
only in a separate key file beside the output directory (default `<output>.key.json`), which must
not be given to scorers. Output order is deterministic for a given seed and input set.

This hides variant/agent identity; it cannot make a human forget an answer they have already read.
Dev tool, standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

import eval_manifest as em

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCENARIO_RE = re.compile(r"^(S-\d+)-")
LEADING_COMMENTS = re.compile(r"\A(?:\s*<!--.*?-->)*\s*", re.DOTALL)


def strip_answer(text: str) -> str:
    """Remove leading HTML metadata comments and surrounding whitespace."""
    return LEADING_COMMENTS.sub("", text, count=1).strip() + "\n"


def scenario_from_name(path: str) -> str | None:
    match = SCENARIO_RE.match(os.path.basename(path))
    return match.group(1) if match else None


def _digest(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


def make_packet(files: list[str], seed: str, output: str) -> tuple[dict, dict]:
    """Build packet and key dictionaries; does not write files."""
    if not files:
        raise ValueError("no input files")
    packet_items = []
    key_items = {}
    cases: dict[str, dict] = {}
    seen_source: set[str] = set()
    for path in files:
        real = os.path.abspath(path)
        if real in seen_source:
            raise ValueError(f"duplicate input file: {path}")
        seen_source.add(real)
        try:
            rel = os.path.relpath(real, ROOT).replace(os.sep, "/")
        except ValueError:
            rel = real
        with open(real, encoding="utf-8") as handle:
            raw = handle.read()
        answer = strip_answer(raw)
        if not answer.strip():
            raise ValueError(f"{path} has no answer text")
        scenario = None
        try:
            meta = em.result_metadata(raw)
            scenario = meta.get("scenario")
        except ValueError:
            meta = {"_format": "none"}
        scenario = scenario or scenario_from_name(path)
        if not scenario:
            raise ValueError(f"cannot identify scenario for {path}")
        if not os.path.exists(os.path.join(em.SCENARIOS_DIR, f"{scenario}.md")):
            raise ValueError(f"unknown scenario {scenario} in {path}")
        prompt = em.scenario_prompt(scenario)
        answer_hash = em.sha256_text(answer)
        packet_id = "P-" + _digest(seed, "packet", rel, answer_hash)[:10].upper()
        case_id = "C-" + _digest(seed, "case", scenario)[:8].upper()
        if any(item["packet_id"] == packet_id for item in packet_items):
            raise ValueError(f"packet id collision for {path}; change the seed")
        cases.setdefault(case_id, {"scenario_prompt": prompt})
        packet_items.append({
            "packet_id": packet_id,
            "case_id": case_id,
            "answer_file": f"answers/{packet_id}.md",
        })
        key_items[packet_id] = {
            "case_id": case_id,
            "source": rel,
            "scenario": scenario,
            "meta": meta,
            "answer_sha256": answer_hash,
        }
    packet_items.sort(key=lambda item: _digest(seed, "order", item["packet_id"]))
    packet = {
        "schema": 1,
        "instructions": "Score each packet independently against the rubric; do not read the "
                        "private key file.",
        "cases": cases,
        "items": packet_items,
    }
    key = {
        "schema": 1,
        "seed": seed,
        "output": output,
        "warning": "PRIVATE: contains variant/agent mapping; keep away from scorers until final.",
        "items": key_items,
    }
    return packet, key


def default_key_path(output: str) -> str:
    """Return the private key path outside the packet directory."""
    return output.rstrip("/\\") + ".key.json"


def _inside(child: str, parent: str) -> bool:
    child_real = os.path.realpath(child)
    parent_real = os.path.realpath(parent)
    try:
        return os.path.commonpath([child_real, parent_real]) == parent_real
    except ValueError:
        return False


def write_packet(packet: dict, key: dict, answers: dict[str, str], output: str,
                 force: bool = False, key_path: str | None = None) -> None:
    key_path = key_path or default_key_path(output)
    if _inside(key_path, output):
        raise ValueError("key file must be outside the packet output directory")
    if os.path.exists(output) and os.listdir(output) and not force:
        raise ValueError(f"{output} exists and is not empty; choose a new directory or use --force")
    if os.path.exists(key_path) and not force:
        raise ValueError(f"{key_path} exists; choose a new key path or use --force")
    os.makedirs(os.path.join(output, "answers"), exist_ok=True)
    for item in packet["items"]:
        packet_id = item["packet_id"]
        with open(os.path.join(output, item["answer_file"]), "w", encoding="utf-8") as handle:
            handle.write(answers[packet_id])
    with open(os.path.join(output, "packet.json"), "w", encoding="utf-8") as handle:
        json.dump(packet, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.makedirs(os.path.dirname(os.path.abspath(key_path)), exist_ok=True)
    with open(key_path, "w", encoding="utf-8") as handle:
        json.dump(key, handle, indent=2, sort_keys=True)
        handle.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Blind saved eval outputs for independent scoring.")
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", required=True)
    parser.add_argument("--key", help="private key path outside the output directory "
                                      "(default: <output>.key.json)")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    try:
        packet, key = make_packet(args.files, args.seed, args.output)
        answers = {}
        for item in packet["items"]:
            source = key["items"][item["packet_id"]]["source"]
            path = source if os.path.isabs(source) else os.path.join(ROOT, source)
            with open(path, encoding="utf-8") as handle:
                answers[item["packet_id"]] = strip_answer(handle.read())
        key_path = args.key or default_key_path(args.output)
        write_packet(packet, key, answers, args.output, args.force, key_path)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {len(packet['items'])} blinded items to {args.output} "
          f"({len(packet['cases'])} cases); private key is {key_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
