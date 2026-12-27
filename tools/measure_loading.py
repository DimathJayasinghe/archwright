#!/usr/bin/env python3
"""Count how often an agent opens the skill for short, rushed requests.

Usage:
    python3 tools/measure_loading.py --agent claude|codex [--skill-src DIR] [--prompts FILE] [--jobs 3]
        [--timeout 300]

Each prompt in evals/loading-prompts.json runs once in a temporary copy of its fixture with the skill
installed. A run is stopped as soon as the agent opens the skill, so loaded runs cost very little.
Dev tool only: it sends the prompts to the agent CLI, which uses the user's own account.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

import run_eval

SKILL_FILE = "archwright/SKILL.md"


DEFAULT_PROMPTS = os.path.join(run_eval.ROOT, "evals", "loading-prompts.json")


def load_cases(path: str = DEFAULT_PROMPTS) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def opened_skill(agent: str, line: str) -> bool:
    """True when this line of the agent's event stream shows it opening the skill."""
    try:
        event = json.loads(line)
    except ValueError:
        return False
    if not isinstance(event, dict):
        return False
    if agent == "codex":
        item = event.get("item")
        return (isinstance(item, dict) and item.get("type") == "command_execution"
                and SKILL_FILE in str(item.get("command", "")))
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    for part in content if isinstance(content, list) else []:
        if not isinstance(part, dict) or part.get("type") != "tool_use":
            continue
        inputs = part.get("input") or {}
        if part.get("name") == "Skill" and inputs.get("skill") == "archwright":
            return True
        if SKILL_FILE in str(inputs.get("file_path", "")) + str(inputs.get("command", "")):
            return True
    return False


def streaming_command(agent: str, prompt: str, workdir: str) -> list[str]:
    command = run_eval.build_command(agent, prompt, workdir, os.path.join(workdir, ".last-message.txt"))
    if agent == "codex":
        return command[:2] + ["--json"] + command[2:]
    return command[:2] + ["--output-format", "stream-json", "--verbose"] + command[2:]


def _stop(process: subprocess.Popen) -> None:
    """Stop the agent this tool started, together with its child processes."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


def run_case(agent: str, case: dict, skill_src: str, timeout: int) -> str:
    """'loaded', 'skipped', or 'error: ...' for one prompt."""
    with tempfile.TemporaryDirectory(prefix="archwright-load-") as workdir, \
            tempfile.TemporaryDirectory(prefix="archwright-empty-home-") as home:
        if case["fixture"]:
            shutil.copytree(os.path.join(run_eval.ROOT, case["fixture"]), workdir, dirs_exist_ok=True)
        for folder in run_eval.SKILL_DIRS[agent]:
            shutil.copytree(skill_src, os.path.join(workdir, folder, "archwright"),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        env = run_eval.isolate_codex(dict(os.environ), home) if agent == "codex" else dict(os.environ)
        process = subprocess.Popen(streaming_command(agent, case["prompt"], workdir), cwd=workdir, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                   errors="replace", start_new_session=True)
        expired = threading.Event()
        timer = threading.Timer(timeout, lambda: (expired.set(), _stop(process)))
        timer.start()
        lines = 0
        try:
            for line in process.stdout:
                lines += 1
                if opened_skill(agent, line):
                    _stop(process)
                    return "loaded"
        finally:
            timer.cancel()
            process.wait()
            process.stdout.close()
        if expired.is_set():
            return "error: timed out"
        if process.returncode != 0 or not lines:
            return f"error: exit {process.returncode}"
        return "skipped"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--agent", choices=["claude", "codex"], required=True)
    parser.add_argument("--skill-src", default=run_eval.SKILL_SRC)
    parser.add_argument("--prompts", default=DEFAULT_PROMPTS)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(argv)
    cases = load_cases(args.prompts)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda c: run_case(args.agent, c, args.skill_src, args.timeout), cases))
    for case, result in zip(cases, results):
        print(f"{result:8} {case['prompt']}")
    finished = [r for r in results if not r.startswith("error")]
    print(f"{args.agent}: loaded {results.count('loaded')} of {len(finished)} finished runs")
    return 0 if len(finished) == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
