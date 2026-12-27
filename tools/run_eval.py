#!/usr/bin/env python3
"""Run eval scenarios against installed agent CLIs and save the raw outputs.

Usage:
    python3 tools/run_eval.py --variant baseline|skill --agents codex,opencode \
        --scenarios S-01,S-05 [--run 1] [--jobs 4] [--timeout 900]

A scenario with a `Writes: yes` line gets a copy of its fixture as a git repository that the agent
may change; the files it created or edited are saved in a `.files` folder next to the answer.

Each run uses a fresh empty temporary directory. With --variant skill, skills/archwright is
copied to <tmp>/.agents/skills/archwright (scanned by Codex, Gemini CLI, and opencode as a workspace skill).
Outputs go to evals/baselines/ or evals/results/ as <scenario>-<agent>-run<N>.md.
Dev tool only: it sends the scenario prompt to the agent CLI, which uses the user's own account.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import eval_manifest as em

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SKILL_SRC = os.path.join(ROOT, "skills", "archwright")


def load_prompt(scenario: str) -> str:
    path = os.path.join(ROOT, "evals", "scenarios", f"{scenario}.md")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"## Prompt\s+```text\n(.*?)\n```", text, re.DOTALL)
    if not match:
        raise ValueError(f"no prompt block in {path}")
    return match.group(1).strip()


def load_fixture(scenario: str):
    path = os.path.join(ROOT, "evals", "scenarios", f"{scenario}.md")
    with open(path, encoding="utf-8") as handle:
        match = re.search(r"^Fixture:\s*(\S+)\s*$", handle.read(), re.MULTILINE)
    return os.path.join(ROOT, match.group(1)) if match else None


def writes_flag(scenario_text: str) -> bool:
    return bool(re.search(r"^Writes:\s*yes\s*$", scenario_text, re.MULTILINE))


# Folders and files that belong to the run itself, not to the agent's work.
RUN_FOLDERS = {".git", ".agents", ".claude", ".gemini"}
RUN_FILES = {".last-message.txt", "opencode.json"}
MAX_SAVED_BYTES = 200_000


def private_folder() -> str:
    """A folder a writing agent cannot reach: its sandbox may write to the work folder and to /tmp."""
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    base = os.path.join(base, "archwright-eval")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return tempfile.mkdtemp(prefix="run-", dir=base)


def is_regular(path: str) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def read_inside(root: str, relative: str, limit: int = 10_000_000):
    """Bytes of a plain file under root, or None.

    Opens one folder at a time without following links and reads from that same handle, so a process
    an agent left behind cannot swap in a link between a check and the read.
    """
    *parents, name = relative.split("/")
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        path = os.path.join(root, *parents, name)
        inside = os.path.realpath(path) == os.path.join(os.path.realpath(root), *parents, name)
        if not (inside and is_regular(path)):
            return None
        with open(path, "rb") as stream:
            data = stream.read(limit + 1)
        return data if len(data) <= limit else None
    folder = None
    try:
        folder = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in parents:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = child
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(handle, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            data = stream.read(limit + 1)
        return data if len(data) <= limit else None
    except OSError:
        return None
    finally:
        if folder is not None:
            os.close(folder)


def read_regular_file(path: str) -> str:
    """The text of a plain file. Nothing for a link, a pipe, or a missing file, so that an agent
    cannot make the runner copy some other file into a committed result."""
    data = read_inside(os.path.dirname(path) or ".", os.path.basename(path))
    return "" if data is None else data.decode("utf-8", "replace")


def snapshot(workdir: str) -> dict:
    """Relative path to content hash for every file the agent could have written."""
    found = {}
    for folder, dirs, files in os.walk(workdir):
        dirs[:] = [d for d in dirs if d not in RUN_FOLDERS and d != "__pycache__"]
        for name in files:
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, workdir).replace(os.sep, "/")
            if relative in RUN_FILES or not is_regular(path):
                continue
            size = os.lstat(path).st_size
            if size > MAX_SAVED_BYTES:
                found[relative] = f"size:{size}"
                continue
            data = read_inside(workdir, relative, MAX_SAVED_BYTES)
            if data is not None:
                found[relative] = em.sha256_bytes(data)
    return found


def changed_files(workdir: str, before: dict) -> list:
    return sorted(name for name, digest in snapshot(workdir).items() if before.get(name) != digest)


def save_changed(workdir: str, names: list, destination: str) -> None:
    shutil.rmtree(destination, ignore_errors=True)
    for name in names:
        data = read_inside(workdir, name, MAX_SAVED_BYTES)
        if data is None:
            continue
        target = os.path.join(destination, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(data)


def make_repository(workdir: str) -> None:
    git = ["git", "-C", workdir, "-c", "user.name=eval", "-c", "user.email=eval@example.invalid",
           "-c", "commit.gpgsign=false"]
    for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(git + arguments, check=True, capture_output=True)


def build_command(agent: str, prompt: str, workdir: str, last_message_file: str, writes: bool = False):
    if agent == "codex":
        # --ignore-user-config keeps the author's model choice, plugins, and MCP servers out of the
        # run (login is still used); record the CLI's default model with the result.
        sandbox = "workspace-write" if writes else "read-only"  # writes: no network either way
        return ["codex", "exec", "--ignore-user-config", "--skip-git-repo-check", "--sandbox",
                sandbox, "-C", workdir,
                "-o", last_message_file, prompt]
    if agent == "gemini":
        return ["gemini", "-p", prompt, "--approval-mode", "plan"]
    if agent == "opencode":
        return ["opencode", "run", "--standalone", "--archived", prompt]
    if agent == "claude":
        # Uses the logged-in session. --setting-sources project skips the author's user settings
        # (hooks, plugins, output styles) and --strict-mcp-config skips their MCP servers; project
        # skills still load. Checked 2026-12-02: the run saw archwright and none of the author's
        # plugins. acceptEdits confines writes to the temporary workdir (for the scratch file), and
        # shell access is limited to the skill's own scripts, by relative and absolute path.
        scripts = ".claude/skills/archwright/scripts"
        allowed = [f"Bash(python3 {scripts}/*)", f"Bash(python3 {os.path.join(workdir, scripts)}/*)"]
        return ["claude", "-p", "--setting-sources", "project", "--strict-mcp-config",
                "--permission-mode", "acceptEdits", "--allowedTools", *allowed, "--", prompt]
    if agent == "cursor":
        # Ask mode is read-only. Needs a prior `agent login` or CURSOR_API_KEY.
        return ["cursor-agent", "-p", "--mode", "ask", "--output-format", "text", prompt]
    if agent == "antigravity":
        # Plan mode keeps the session read-only.
        return ["agy", "--mode", "plan", "-p", prompt]
    raise ValueError(f"unsupported agent: {agent}")


# Where each agent looks for project-scope skills (vendor docs, checked 2026-12-02; opencode seen
# working). The skill is copied to every listed folder.
SKILL_DIRS = {
    "codex": [".agents/skills"],
    "gemini": [".agents/skills", ".gemini/skills"],
    "opencode": [".agents/skills"],
    "claude": [".claude/skills"],
    "cursor": [".agents/skills"],
    "antigravity": [".agents/skills"],
}
AGENTS = sorted(SKILL_DIRS)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def clean_opencode_output(text: str):
    """Strip terminal escapes and the leading '> agent . model' banner.

    Returns (model_name, answer). model_name is "unknown" when no banner is found.
    """
    text = ANSI_RE.sub("", text).replace("\r", "")
    lines = text.split("\n")
    model = "unknown"
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and lines[0].startswith(">"):
        parts = lines[0].split("\u00b7")
        if len(parts) > 1:
            model = parts[-1].strip() or "unknown"
        lines.pop(0)
    return model, "\n".join(lines).strip()


def skill_version() -> str:
    """Short git commit of the repository, with '+dirty' when skills/ has uncommitted changes."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "skills"], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return sha + ("+dirty" if dirty else "")


def opencode_answer(stdout: str, stderr: str):
    """opencode prints the '> agent . model' banner on stderr and the answer on stdout."""
    model_out, answer = clean_opencode_output(stdout)
    model_err, err_text = clean_opencode_output(stderr or "")
    if not answer:  # some runs print the whole transcript, answer included, on stderr only
        answer = err_text
    return (model_err if model_err != "unknown" else model_out), answer


# opencode stops a non-interactive run when the agent asks for a tool that needs approval (web search
# cost S-01 and S-21 run 2). Denying web tools explicitly makes the agent continue without them.
# Checked with opencode v2.4.3 on 2026-12-02.
OPENCODE_CONFIG = {
    "$schema": "https://opencode.ai/config.json",
    "permission": {"webfetch": "deny", "websearch": "deny"},
}


def prepare_workdir(agent: str, workdir: str) -> None:
    """Write per-agent settings that make unattended runs finish."""
    if agent == "opencode":
        path = os.path.join(workdir, "opencode.json")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(OPENCODE_CONFIG, handle, indent=2)


def build_metadata(scenario: str, agent: str, variant: str, run: int, prompt: str,
                   code: int, elapsed: float, model: str, skill_src: str = SKILL_SRC) -> dict:
    scenario_path = os.path.join(ROOT, "evals", "scenarios", f"{scenario}.md")
    return {
        "scenario": scenario,
        "agent": agent,
        "variant": variant,
        "run": run,
        "date": datetime.date.today().isoformat(),
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "exit": code,
        "seconds": round(elapsed, 1),
        "skill_version": skill_version() if variant == "skill" else "none",
        "skill_tree_sha256": em.skill_tree_sha256(skill_src) if variant == "skill" else "",
        "skill_src": os.path.relpath(skill_src, ROOT).replace(os.sep, "/")
        if os.path.abspath(skill_src).startswith(ROOT + os.sep) else "external",
        "model": model,
        "prompt_sha256": em.sha256_text(prompt),
        "scenario_file_sha256": em.sha256_file(scenario_path),
        "rubric_version": em.RUBRIC_VERSION,
        "rubric_sha256": em.rubric_sha256(),
        "manifest_schema": em.MANIFEST_SCHEMA,
    }


def build_header(metadata: dict, prompt: str) -> str:
    return (
        f"<!-- scenario: {metadata['scenario']} | agent: {metadata['agent']} | "
        f"variant: {metadata['variant']} | run: {metadata['run']}\n"
        f"     date: {metadata['date']} | exit: {metadata['exit']} | "
        f"seconds: {metadata['seconds']:.0f} | skill: {metadata['skill_version']}"
        f"{' | model: ' + metadata['model'] if metadata['model'] else ''}\n"
        f"     prompt: {prompt} -->\n"
        f"<!-- eval-metadata {json.dumps(metadata, sort_keys=True)} -->\n\n"
    )


PYTHON_NAMES = ["python", "python2", "python3", "py"] + [f"python3.{n}" for n in range(8, 17)]


def hide_python(folder: str) -> str:
    """Put failing stand-ins for every Python command in folder. Returns the file that logs calls."""
    log = os.path.join(folder, "python-calls.log")
    for name in PYTHON_NAMES:
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\necho \"{name} $*\" >> '{log}'\n"
                         f"echo '{name}: command not found' >&2\nexit 127\n")
        os.chmod(path, 0o755)
    return log


def isolate_codex(env: dict, empty_home: str) -> dict:
    """Codex loads skills from $HOME/.agents/skills, which would leak other skills into both arms.

    Point HOME at an empty folder and keep CODEX_HOME, which holds the sign-in, where it was.
    """
    codex_home = env.get("CODEX_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".codex")
    return dict(env, HOME=empty_home, CODEX_HOME=codex_home)


def python_note(agent: str, calls: list[str]) -> str:
    """Header line for a run with Python hidden. Codex runs read-only, so its calls cannot be logged."""
    if agent == "codex":
        return "<!-- python hidden | calls not recorded: the sandbox is read-only -->\n"
    tried = "; ".join(sorted({call.split()[0] for call in calls})) or "none"
    return f"<!-- python hidden | calls attempted: {len(calls)} | names: {tried} -->\n"


def work_parent(writes: bool):
    """Where the run's folder is made. A writing sandbox may change its work folder and /tmp, so a
    folder under /tmp could be swapped for a link before collection. It cannot write to /var/tmp
    (checked with `codex sandbox` 0.173.0 on 2026-12-27). None means the usual temporary folder."""
    return "/var/tmp" if writes and os.path.isdir("/var/tmp") else None


def run_one(agent: str, scenario: str, variant: str, run: int, timeout: int,
            skill_src: str = SKILL_SRC, no_python: bool = False) -> str:
    prompt = load_prompt(scenario)
    outdir = os.path.join(ROOT, "evals", "baselines" if variant == "baseline" else "results")
    os.makedirs(outdir, exist_ok=True)
    out_path = os.path.join(outdir, f"{scenario}-{agent}-run{run}.md")
    with open(os.path.join(ROOT, "evals", "scenarios", f"{scenario}.md"), encoding="utf-8") as handle:
        writes = writes_flag(handle.read())
    with tempfile.TemporaryDirectory(prefix=f"archwright-eval-{scenario}-", dir=work_parent(writes)) as workdir:
        fixture = load_fixture(scenario)
        if fixture:
            shutil.copytree(fixture, workdir, dirs_exist_ok=True)
        if writes:
            make_repository(workdir)
        if variant == "skill":
            for folder in SKILL_DIRS[agent]:
                dest = os.path.join(workdir, folder, "archwright")
                shutil.copytree(skill_src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        prepare_workdir(agent, workdir)
        private = private_folder()
        last_file = os.path.join(private, "last-message.txt")
        env = dict(os.environ, GEMINI_CLI_TRUST_WORKSPACE="true")
        empty_home = None
        if agent == "codex":
            empty_home = tempfile.mkdtemp(prefix="archwright-empty-home-")
            env = isolate_codex(env, empty_home)
        python_log = None
        if no_python:
            shims = tempfile.mkdtemp(prefix="archwright-no-python-")
            python_log = hide_python(shims)
            env["PATH"] = shims + os.pathsep + env["PATH"]
        before = snapshot(workdir) if writes else {}
        command = build_command(agent, prompt, workdir, last_file, writes)
        started = time.time()
        try:
            proc = subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True,
                                  timeout=timeout, stdin=subprocess.DEVNULL)
            code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            code, stdout, stderr = 124, (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""), "timeout"
        answer = stdout
        model = ""
        if agent == "opencode":
            model, answer = opencode_answer(stdout, stderr)
        elif agent in ("cursor", "antigravity", "claude"):
            answer = ANSI_RE.sub("", stdout)
        if agent == "codex" and os.path.exists(last_file):
            answer = read_regular_file(last_file)
        shutil.rmtree(private, ignore_errors=True)
        elapsed = time.time() - started
        written = changed_files(workdir, before) if writes else []
        if writes and code == 0:
            save_changed(workdir, written, out_path[:-len(".md")] + ".files")
        if empty_home:
            shutil.rmtree(empty_home, ignore_errors=True)
        calls = []
        if python_log:
            calls = read_regular_file(python_log).splitlines()
            shutil.rmtree(os.path.dirname(python_log), ignore_errors=True)
    if code != 0 or not answer.strip():
        raise RuntimeError(f"{agent} failed for {scenario} (exit {code}); nothing saved. "
                           f"stderr tail: {stderr.strip()[-300:]}")
    metadata = build_metadata(scenario, agent, variant, run, prompt, code, elapsed, model, skill_src)
    header = build_header(metadata, prompt)
    if writes:
        header += f"<!-- files written: {', '.join(written) or 'none'} -->\n\n"
    if no_python:
        header += python_note(agent, calls)
    with open(out_path, "w", encoding="utf-8") as handle:
        handle.write(header + answer.strip() + "\n")
    return f"{os.path.relpath(out_path, ROOT)} (exit {code}, {elapsed:.0f}s, {len(answer)} chars)"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", choices=["baseline", "skill"], required=True)
    parser.add_argument("--agents", default="codex", help="comma list of: " + ", ".join(AGENTS))
    parser.add_argument("--scenarios", required=True)
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--no-python", action="store_true",
                        help="make every Python command fail for the agent, and record the attempts")
    parser.add_argument("--skill-src", default=SKILL_SRC,
                        help="skill folder to test (default: skills/archwright; use an installed copy "
                             "to test a release)")
    args = parser.parse_args(argv)
    unknown = [a for a in args.agents.split(",") if a not in SKILL_DIRS]
    if unknown:
        parser.error(f"unknown agent(s): {', '.join(unknown)}; choose from {', '.join(AGENTS)}")
    jobs = [(a, s) for s in args.scenarios.split(",") for a in args.agents.split(",")]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, a, s, args.variant, args.run, args.timeout, args.skill_src,
                               args.no_python) for a, s in jobs]
        for future in futures:
            try:
                print(future.result(), flush=True)
            except Exception as exc:  # report and continue with the other runs
                print(f"FAILED: {exc}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
