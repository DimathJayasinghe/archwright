#!/usr/bin/env python3
"""Build and verify reproducible evaluation manifests.

Usage:
    python3 tools/eval_manifest.py build [--out evals/manifest.json] [--skill-src PATH]
    python3 tools/eval_manifest.py verify RESULT.md [RESULT.md ...] [--allow-legacy]
    python3 tools/eval_manifest.py check-dir DIR [--allow-legacy]

`build` writes a deterministic manifest of the current skill tree, rubric, scenarios, and prompts.
`verify` compares a saved result header with the current scenario prompt and rubric. Result headers
written after this tool exists carry a JSON `eval-metadata` comment and must include every provenance
field. Historical results use a legacy plain-text header and are an ERROR by default; `--allow-legacy`
reports them as unverifiable warnings instead of silently treating them as verified.

Dev tool, standard library only.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SKILL_SRC = os.path.join(ROOT, "skills", "archwright")
SCENARIOS_DIR = os.path.join(ROOT, "evals", "scenarios")
RUBRIC_PATH = os.path.join(ROOT, "evals", "rubric-v2.md")
MANIFEST_SCHEMA = 1
RUBRIC_VERSION = "2.0"
PROMPT_RE = re.compile(r"## Prompt\s+```text\n(.*?)\n```", re.DOTALL)
META_RE = re.compile(r"<!--\s*eval-metadata\s*(\{.*?\})\s*-->", re.DOTALL)
LEGACY_RE = re.compile(r"<!--\s*scenario:\s*(.*?)\s*-->\s*", re.DOTALL)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: str) -> str:
    with open(path, "rb") as handle:
        return sha256_bytes(handle.read())


def skill_tree_sha256(skill_src: str = SKILL_SRC) -> str:
    """Hash relative paths and bytes of all skill files, excluding generated caches."""
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(skill_src):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for filename in sorted(filenames):
            if filename.endswith(".pyc"):
                continue
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, skill_src).replace(os.sep, "/")
            digest.update(rel.encode("utf-8") + b"\0")
            with open(path, "rb") as handle:
                digest.update(handle.read())
            digest.update(b"\0")
    return digest.hexdigest()


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def skill_version() -> str:
    """Short git commit, with '+dirty' when skills/ has uncommitted changes."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "skills"], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return sha + ("+dirty" if dirty else "")


def scenario_prompt(scenario: str) -> str:
    path = os.path.join(SCENARIOS_DIR, f"{scenario}.md")
    with open(path, encoding="utf-8") as handle:
        match = PROMPT_RE.search(handle.read())
    if not match:
        raise ValueError(f"no prompt block in {path}")
    return match.group(1).strip()


def scenario_meta(scenario: str) -> dict[str, str]:
    path = os.path.join(SCENARIOS_DIR, f"{scenario}.md")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    meta: dict[str, str] = {}
    for key in ("Depth", "Mode"):
        match = re.search(rf"^{key}:\s*(\S+)\s*$", text, re.MULTILINE)
        if match:
            meta[key.lower()] = match.group(1)
    return meta


def scenario_ids() -> list[str]:
    return sorted(os.path.splitext(os.path.basename(p))[0]
                  for p in glob.glob(os.path.join(SCENARIOS_DIR, "S-*.md")))


def rubric_sha256() -> str:
    if os.path.exists(RUBRIC_PATH):
        return sha256_file(RUBRIC_PATH)
    return ""


def build_manifest(skill_src: str = SKILL_SRC, scenarios: list[str] | None = None) -> dict:
    items = {}
    for scenario in scenarios or scenario_ids():
        path = os.path.join(SCENARIOS_DIR, f"{scenario}.md")
        prompt = scenario_prompt(scenario)
        items[scenario] = {
            "file_sha256": sha256_file(path),
            "prompt_sha256": sha256_text(prompt),
            "prompt_chars": len(prompt),
            **scenario_meta(scenario),
        }
    return {
        "schema": MANIFEST_SCHEMA,
        "rubric": {
            "version": RUBRIC_VERSION,
            "path": os.path.relpath(RUBRIC_PATH, ROOT).replace(os.sep, "/"),
            "sha256": rubric_sha256(),
        },
        "skill": {
            "git_commit": git_commit(),
            "skill_version": skill_version(),
            "tree_sha256": skill_tree_sha256(skill_src),
        },
        "scenarios": items,
    }


def write_manifest(path: str = os.path.join(ROOT, "evals", "manifest.json"),
                   skill_src: str = SKILL_SRC) -> dict:
    manifest = build_manifest(skill_src)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return manifest


def result_metadata(text: str) -> dict:
    """Parse metadata from a result answer. Legacy headers return only old fields."""
    match = META_RE.search(text)
    if match:
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid eval-metadata JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("eval-metadata must be a JSON object")
        data["_format"] = "manifest"
        return data
    legacy = LEGACY_RE.search(text)
    if not legacy:
        raise ValueError("no eval metadata header found")
    raw = legacy.group(1)
    # Legacy headers wrap with newline + indentation instead of '|' before continuation fields.
    raw = re.sub(r"\n\s+(?=(?:agent|variant|run|date|exit|seconds|skill|model|prompt):)",
                 " | ", raw)
    fields: dict[str, object] = {"_format": "legacy"}
    entries = raw.split("|")
    fields["scenario"] = entries[0].strip()
    for piece in entries[1:]:
        if ":" not in piece:
            continue
        key, value = piece.split(":", 1)
        fields[key.strip().lower().replace(" ", "_")] = value.strip()
    return fields


def verify_result(path: str, allow_legacy: bool = False) -> list[str]:
    """Return problems for one result file.

    Legacy headers cannot prove prompt, rubric, or skill provenance. They are an ERROR by default
    and a WARN when `allow_legacy` is true. Current JSON metadata must include every provenance
    field; a missing field is an error, not a silent skip.
    """
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    try:
        meta = result_metadata(text)
    except ValueError as exc:
        return [f"ERROR {path}: {exc}"]
    if meta.get("_format") == "legacy":
        level = "WARN" if allow_legacy else "ERROR"
        return [f"{level} {path}: legacy header, prompt/rubric hashes cannot be verified"]
    problems: list[str] = []
    scenario = meta.get("scenario")
    if not isinstance(scenario, str) or not scenario:
        return [f"ERROR {path}: metadata has no scenario"]
    scenario_path = os.path.join(SCENARIOS_DIR, f"{scenario}.md")
    if not os.path.exists(scenario_path):
        return [f"ERROR {path}: scenario {scenario} does not exist"]

    schema = meta.get("manifest_schema")
    if isinstance(schema, bool) or schema != MANIFEST_SCHEMA:
        problems.append(f"ERROR {path}: manifest_schema {schema!r} != {MANIFEST_SCHEMA}")

    for field in ("prompt_sha256", "rubric_sha256", "scenario_file_sha256", "skill_tree_sha256"):
        if not isinstance(meta.get(field), str):
            problems.append(f"ERROR {path}: metadata missing string field {field}")

    current_prompt_hash = sha256_text(scenario_prompt(scenario))
    prompt_hash = meta.get("prompt_sha256")
    if isinstance(prompt_hash, str) and prompt_hash != current_prompt_hash:
        problems.append(f"ERROR {path}: prompt_sha256 differs from current {scenario} prompt")
    version = meta.get("rubric_version")
    if version != RUBRIC_VERSION:
        problems.append(f"ERROR {path}: rubric_version {version!r} != {RUBRIC_VERSION!r}")
    rubric_hash = meta.get("rubric_sha256")
    if isinstance(rubric_hash, str) and rubric_hash != rubric_sha256():
        problems.append(f"ERROR {path}: rubric_sha256 differs from current evals/rubric-v2.md")
    scenario_hash = meta.get("scenario_file_sha256")
    if isinstance(scenario_hash, str) and scenario_hash != sha256_file(scenario_path):
        problems.append(f"WARN {path}: scenario_file_sha256 changed (notes/metadata since run)")

    variant = meta.get("variant")
    skill_hash = meta.get("skill_tree_sha256")
    if variant == "skill":
        if isinstance(skill_hash, str) and not re.fullmatch(r"[0-9a-f]{64}", skill_hash):
            problems.append(f"ERROR {path}: skill_tree_sha256 is not a SHA-256 hex digest")
        elif isinstance(skill_hash, str) and skill_hash != skill_tree_sha256():
            problems.append(f"WARN {path}: skill tree differs from current skills/archwright")
    elif isinstance(skill_hash, str) and skill_hash:
        problems.append(f"ERROR {path}: non-skill variant records a skill_tree_sha256")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build and verify evaluation manifests.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build")
    p.add_argument("--out", default=os.path.join(ROOT, "evals", "manifest.json"))
    p.add_argument("--skill-src", default=SKILL_SRC)
    p = sub.add_parser("verify")
    p.add_argument("files", nargs="+")
    p.add_argument("--allow-legacy", action="store_true",
                   help="report legacy headers as WARN instead of ERROR")
    p = sub.add_parser("check-dir")
    p.add_argument("dir", default=os.path.join(ROOT, "evals", "results"), nargs="?")
    p.add_argument("--allow-legacy", action="store_true",
                   help="report legacy headers as WARN instead of ERROR")
    args = parser.parse_args(argv)
    if args.command == "build":
        manifest = write_manifest(args.out, args.skill_src)
        print(f"wrote {os.path.relpath(args.out, ROOT)}: {len(manifest['scenarios'])} scenarios, "
              f"skill tree {manifest['skill']['tree_sha256'][:12]}, rubric {manifest['rubric']['version']}")
        return 0
    files = args.files if args.command == "verify" else sorted(
        p for p in glob.glob(os.path.join(args.dir, "S-*-run*.md"))
        if not p.endswith("-full.md"))
    errors = 0
    for path in files:
        for line in verify_result(path, args.allow_legacy):
            print(line)
            if line.startswith("ERROR"):
                errors += 1
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
