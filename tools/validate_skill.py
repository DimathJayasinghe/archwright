#!/usr/bin/env python3
"""Validate an Agent Skills directory against the rules in docs/skill-build-guide.md (section 3).

Usage:
    python3 tools/validate_skill.py skills/archwright

Prints one "CODE: message" line per violation and exits 1 if there are any, else 0.
Standard library only; this is a dev-time check, not part of the shipped skill.
"""
from __future__ import annotations

import os
import re
import sys

ALLOWED_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PATH_RE = re.compile(r"\b((?:references|scripts|assets)/[A-Za-z0-9_./-]*[A-Za-z0-9_])")
MAX_LINES = 500
MAX_NAME = 64
MAX_DESC = 1024
MAX_COMPAT = 500


def _parse_frontmatter(text: str):
    """Return (dict, error). Supports key: value, folded or literal block scalars, and nested maps."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return None, "SKILL.md must start with a --- frontmatter fence"
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, "frontmatter is not closed with ---"
    data: dict[str, str] = {}
    key = None
    for line in lines[1:end]:
        if not line.strip():
            continue
        if line[0] not in " \t":
            if ":" not in line:
                return None, f"cannot parse frontmatter line: {line!r}"
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            data[key] = "" if value in (">", ">-", "|", "|-") else value.strip("\"'")
        elif key is not None:
            data[key] = (data[key] + " " + line.strip()).strip()
    return data, None


def validate(skill_dir: str) -> list[str]:
    problems: list[str] = []
    skill_dir = os.path.abspath(skill_dir)
    skill_md = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(skill_md):
        return ["NO_SKILL_MD: SKILL.md not found"]
    with open(skill_md, encoding="utf-8") as handle:
        text = handle.read()
    meta, error = _parse_frontmatter(text)
    if error:
        problems.append(f"FRONTMATTER: {error}")
    else:
        name = meta.get("name", "")
        if not name:
            problems.append("NAME_MISSING: name is required")
        else:
            if not NAME_RE.match(name) or len(name) > MAX_NAME:
                problems.append(f"NAME_FORMAT: name {name!r} must be lowercase letters, digits, single hyphens, at most 64 chars")
            if name != os.path.basename(skill_dir):
                problems.append(f"NAME_DIR: name {name!r} must equal the directory name {os.path.basename(skill_dir)!r}")
        desc = meta.get("description", "")
        if not desc:
            problems.append("DESC_MISSING: description is required")
        elif len(desc) > MAX_DESC:
            problems.append(f"DESC_LENGTH: description is {len(desc)} chars, limit {MAX_DESC}")
        if len(meta.get("compatibility", "")) > MAX_COMPAT:
            problems.append(f"COMPAT_LENGTH: compatibility exceeds {MAX_COMPAT} chars")
        for key in meta:
            if key not in ALLOWED_KEYS:
                problems.append(f"UNKNOWN_KEY: frontmatter key {key!r} is not in the specification")
    line_count = len(text.replace("\r\n", "\n").rstrip("\n").split("\n"))
    if line_count >= MAX_LINES:
        problems.append(f"BODY_LINES: SKILL.md has {line_count} lines, must be under {MAX_LINES}")
    for ref in sorted(set(PATH_RE.findall(text))):
        if not os.path.exists(os.path.join(skill_dir, ref)):
            problems.append(f"MISSING_FILE: SKILL.md refers to {ref} which does not exist")
    refs_root = os.path.join(skill_dir, "references")
    if os.path.isdir(refs_root):
        for folder, _dirs, files in os.walk(refs_root):
            rel_folder = os.path.relpath(folder, refs_root)
            depth_ok = rel_folder in (".", "designs")
            for filename in sorted(files):
                rel = os.path.normpath(os.path.join("references", rel_folder, filename))
                if not depth_ok:
                    problems.append(f"REF_NESTING: {rel} is nested too deep (only references/ and references/designs/ allowed)")
                if filename.lower().endswith(".md"):
                    with open(os.path.join(folder, filename), encoding="utf-8") as handle:
                        head = "".join(handle.readline() for _ in range(5))
                    if "when to read this" not in head.lower():
                        problems.append(f"REF_HEADER: {rel} must say 'When to read this' within its first 5 lines")
    problems.extend(_check_shipped_text(skill_dir))
    return problems


# Paths that exist only in the development repository, not in an installed skill.
REPO_ONLY_RE = re.compile(r"`((?:docs|tools|evals)/[^`\s]+)`")
# Agent products the shipped skill must not name (tool-neutral rule in AGENTS.md).
VENDOR_RE = re.compile(r"\b(Claude|Codex|Gemini CLI|Cursor (?:IDE|agent|editor)|Copilot|opencode|ChatGPT)\b")


def _check_shipped_text(skill_dir: str) -> list[str]:
    problems = []
    for folder, _dirs, files in os.walk(skill_dir):
        for filename in sorted(files):
            if not filename.endswith(".md"):
                continue
            path = os.path.join(folder, filename)
            rel = os.path.relpath(path, skill_dir)
            with open(path, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    for ref in REPO_ONLY_RE.findall(line):
                        problems.append(f"REPO_ONLY_REF: {rel}:{number} refers to {ref}, which is not shipped")
                    vendor = VENDOR_RE.search(line)
                    if vendor:
                        problems.append(f"VENDOR_NAME: {rel}:{number} names {vendor.group(1)!r}; keep skill text tool-neutral")
    return problems


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python3 tools/validate_skill.py <skill-directory>", file=sys.stderr)
        return 2
    problems = validate(args[0])
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
