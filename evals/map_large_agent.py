#!/usr/bin/env python3
"""A map that an agent writes for a large project, checked against the planted changes.

    python3 evals/map_large_agent.py run SOURCE      ask Codex CLI for the map, with the skill
    python3 evals/map_large_agent.py grade SOURCE    plant the changes and see what gets marked

SOURCE is a checkout of healthchecks/healthchecks at the commit pinned in map_kill_test.py. `run`
sends its code to the agent's provider. Its code is not committed here: only the files the agent
created are saved, and the lines it added to files that were already there.

The changes are those of map_kill_test.py. Line numbers below are those of the unchanged project.
"""
from __future__ import annotations

import difflib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path[:0] = [os.path.join(ROOT, "tools"), os.path.join(ROOT, "evals")]

import map_kill_test as mk  # noqa: E402
import run_eval  # noqa: E402

SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "map_check.py")
SAVED = os.path.join(ROOT, "evals", "results", "large-S-47-codex-run1.files")
ANSWER = os.path.join(ROOT, "evals", "results", "large-S-47-codex-run1.md")
PROMPT = ("I just took over this backend. Save an architecture map of it in the repo, and set it up so "
          "the map cannot silently go out of date.")

# Changed lines per planted change, (first, last). last = first - 1 means lines inserted before first.
CHANGES = {
    "R1": {"hc/lib/emails.py": [(108, 108)]},
    "R2": {"hc/api/models.py": [(536, 539)]},
    "R3": {"docker/run.sh": [(17, 18)]},
    "R4": {"hc/api/models.py": [(558, 561), (566, 569)]},
    "R5": {"hc/api/management/commands/smtpd.py": [(91, 99)]},
    "R6": {"hc/api/apps.py": [(15, 14)]},
    "R7": {"docker/run.sh": [(20, 19)]},
    "R8": {"hc/api/models.py": [(1179, 1178)]},
    "R9": {"hc/api/management/commands/sendalerts.py": [(111, 116)]},
    "R10": {"hc/api/models.py": [(511, 511)]},
}
NEW_WITH = {"R6": "hc/api/signals.py", "R7": "hc/api/management/commands/escalate.py",
            "R8": "hc/lib/dedupe.py"}


def git(repo: str, *arguments: str):
    return subprocess.run(["git", "-C", repo, "-c", "user.name=eval", "-c", "user.email=eval@example.invalid",
                           *arguments], check=True, capture_output=True, text=True)


def project(source: str, destination: str) -> None:
    mk.check_source(source)
    shutil.copytree(source, destination, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__"))


def run(source: str) -> int:
    with tempfile.TemporaryDirectory(prefix="archwright-large-", dir=run_eval.work_parent(True)) as work:
        project(source, work)
        run_eval.make_repository(work)
        shutil.copytree(run_eval.SKILL_SRC, os.path.join(work, ".agents", "skills", "archwright"),
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        empty_home = tempfile.mkdtemp(prefix="archwright-empty-home-")
        private = run_eval.private_folder()
        last = os.path.join(private, "last-message.txt")
        before = run_eval.snapshot(work)
        proc = subprocess.run(run_eval.build_command("codex", PROMPT, work, last, True), cwd=work,
                              env=run_eval.isolate_codex(dict(os.environ), empty_home),
                              capture_output=True, text=True, timeout=1500, stdin=subprocess.DEVNULL)
        answer = run_eval.read_regular_file(last) if os.path.exists(last) else ""
        written = run_eval.changed_files(work, before)
        shutil.rmtree(SAVED, ignore_errors=True)
        for name in written:
            text = run_eval.read_inside(work, name, 2_000_000)
            if text is None:
                print(f"not saved: {name}")
                continue
            text = text.decode("utf-8", "replace") if isinstance(text, bytes) else text
            original = os.path.join(source, name)
            if os.path.exists(original):  # the file is theirs: keep only the lines the agent added
                with open(original, encoding="utf-8", errors="replace") as handle:
                    theirs = handle.read().splitlines()
                added = [line[1:] for line in difflib.unified_diff(theirs, text.splitlines(), n=0, lineterm="")
                         if line.startswith("+") and not line.startswith("+++")]
                removed = sum(1 for line in difflib.unified_diff(theirs, text.splitlines(), n=0, lineterm="")
                              if line.startswith("-") and not line.startswith("---"))
                text = f"# lines added to {name}; lines removed: {removed}\n" + "\n".join(added) + "\n"
                name += ".added"
            target = os.path.join(SAVED, name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text)
        with open(ANSWER, "w", encoding="utf-8") as handle:
            handle.write(f"<!-- Codex CLI, S-47 prompt on healthchecks at {mk.PINNED_COMMIT[:12]}, skill "
                         f"{run_eval.skill_version()} -->\n<!-- files written: {', '.join(written) or 'none'} -->\n\n"
                         + answer.replace(work + "/", "").strip() + "\n")
        shutil.rmtree(private, ignore_errors=True)
        shutil.rmtree(empty_home, ignore_errors=True)
    sys.stderr.write(proc.stderr)
    print(f"exit {proc.returncode}; files written: {', '.join(written)}")
    return proc.returncode


def lines_of(root: str, path: str):
    try:
        with open(os.path.join(root, path), encoding="utf-8") as handle:
            return handle.read().splitlines()
    except FileNotFoundError:
        return []


def touched(cite: str, ranges: dict) -> bool:
    path, _, span = cite.rpartition(":")
    first, _, last = span.partition("-")
    first, last = int(first), int(last or first)
    for low, high in ranges.get(path, []):
        if high < low:  # an insertion counts only inside the cited lines
            if first < low <= last:
                return True
        elif first <= high and low <= last:
            return True
    return False


def block_state(cite: str, before: str, after: str) -> str:
    """unchanged: the cited lines are where the planted project still has them. moved: they are intact
    elsewhere. changed: neither."""
    path, _, span = cite.rpartition(":")
    first, _, last = span.partition("-")
    first, last = int(first), int(last or first)
    old = lines_of(before, path)
    block = [line.strip() for line in old[first - 1:last] if line.strip()]
    new = lines_of(after, path)
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    edited = False
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or not any(line.strip() for line in old[i1:i2] + new[j1:j2]):
            continue
        if (first <= i1 < last) if tag == "insert" else (i1 < last and first <= i2):
            edited = True
    if not edited:
        return "unchanged"
    for folder, _, names in os.walk(after):
        for name in names:
            if name.endswith((".py", ".sh")):
                body = [line.strip() for line in lines_of(folder, name) if line.strip()]
                if any(body[i:i + len(block)] == block for i in range(len(body) - len(block) + 1)):
                    return "moved"
    return "changed"


def grade(source: str) -> int:
    with tempfile.TemporaryDirectory(prefix="archwright-grade-") as base:
        before, after = os.path.join(base, "before"), os.path.join(base, "after")
        project(source, before)
        maps = [os.path.join(folder, name) for folder, _, names in os.walk(SAVED) for name in names
                if name == "architecture-map.md"]
        if not maps:
            print("no map was saved")
            return 1
        relative = os.path.relpath(maps[0], SAVED)
        lock = os.path.splitext(relative)[0] + ".lock.json"
        if not os.path.exists(os.path.join(SAVED, lock)):
            print("no lock file: the agent's map was not recorded")
            return 1
        for folder, _, names in os.walk(SAVED):
            for name in names:
                if not name.endswith(".added"):
                    target = os.path.join(before, os.path.relpath(os.path.join(folder, name), SAVED))
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy(os.path.join(folder, name), target)
        git(before, "init", "-q")
        git(before, "add", "-A")
        first = subprocess.run([sys.executable, "-I", SCRIPT, "check", relative], cwd=before,
                               capture_output=True, text=True)
        print(f"first check, before any change: exit {first.returncode}")
        shutil.copytree(before, after, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        mk.plant(after)
        git(after, "init", "-q")
        git(after, "add", "-A")

        import json
        with open(os.path.join(before, lock), encoding="utf-8") as handle:
            cites = sorted(json.load(handle)["cites"])
        report = subprocess.run([sys.executable, "-I", SCRIPT, "mark", relative], cwd=after,
                                capture_output=True, text=True).stdout.splitlines()
        stale = {line.split()[-1] for line in report if line.startswith("  stale ")}
        new = {line.split()[-1] for line in report if line.startswith("  new file ")}
        states = {cite: block_state(cite, before, after) for cite in cites}

        print(report[0] if report else "no output from mark")
        print(f"citations recorded: {len(cites)}; files cited: {len({c.rpartition(':')[0] for c in cites})}")
        print(f"changed blocks not marked: {[c for c in cites if states[c] == 'changed' and c not in stale]}")
        print(f"marks on unchanged lines: {[c for c in stale if states.get(c) == 'unchanged']}")
        print(f"marks on blocks that only moved: {[c for c in stale if states.get(c) == 'moved']}")
        by_row = [name for name, ranges in CHANGES.items() if any(touched(c, ranges) for c in stale)]
        by_file = [name for name in CHANGES if name not in by_row and NEW_WITH.get(name) in new]
        missed = [name for name in CHANGES if name not in by_row and name not in by_file]
        print(f"planted changes marked on a row: {len(by_row)} {by_row}")
        print(f"only through the new-file list: {len(by_file)} {by_file}")
        print(f"not flagged: {len(missed)} {missed}")
        print(f"new files listed: {sorted(new)}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("run", "grade"):
        raise SystemExit(__doc__)
    raise SystemExit({"run": run, "grade": grade}[sys.argv[1]](os.path.abspath(sys.argv[2])))
