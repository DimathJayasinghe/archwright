#!/usr/bin/env python3
"""Mark the rows of an architecture map whose cited code has changed.

    python3 map_check.py stamp MAP              record what the map cites; runs once.
                                                --ignore PATH (repeatable) never lists new files there
    python3 map_check.py mark MAP               write STALE marks and new files into the map
    python3 map_check.py check MAP              write nothing; fail if the marks are out of date
    python3 map_check.py accept MAP TARGET...   after review: a citation like src/a.py:10-20,
                                                or a new file listed in the map

A citation is `path:line` or `path:first-last` in backticks, relative to --root (default: the current
folder); several may share one pair of backticks, separated by commas, and a further range without a
path belongs to the file before it. Anything that looks like a citation but cannot be read is
reported, never skipped. Hashes and the list of known files go into MAP's name with .lock.json; no code text is kept.
Exit codes: 0 nothing to do; 1 rows or files to review (mark) or marks out of date (check); 2 error.

Runs no program from the project and calls git only to list tracked files. Needs Python 3.9 or later
and nothing else. Without Python, open each cited line and compare it with its row.

Part of archwright: https://github.com/DimathJayasinghe/archwright
MIT License, Copyright (c) 2026 DimathJayasinghe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

VERSION = "1.3.0"

STALE = " **STALE: cited code changed**"
UNCHECKED = " **UNCHECKED: not recorded yet**"
BANNER = "> Marked by a script."
SPAN = re.compile(r"`([^`]*)`")
CITE = re.compile(r"([^\s:,`]+):(\d+)(?:-(\d+))?")
RANGE = re.compile(r"\d+(?:-\d+)?")
FENCE = re.compile(r"^\s*(```|~~~)")

SOURCE_EXTENSIONS = set((
    ".py .pyi .js .jsx .mjs .cjs .ts .tsx .vue .svelte .go .rb .java .kt .kts .scala .rs .php .cs "
    ".swift .ex .exs .erl .clj .c .h .cc .cpp .hpp .sql .sh .bash .ps1 .yml .yaml .toml .tf .hcl "
    ".proto .graphql .gql .prisma").split())
SOURCE_NAMES = {"Dockerfile", "Makefile", "Procfile", "Jenkinsfile", "Caddyfile"}
# What a citation may end in. A host and port such as `db.internal:5432` ends in none of these.
CITED_EXTENSIONS = SOURCE_EXTENSIONS | set(
    ".json .ini .cfg .conf .xml .html .md .txt .gradle .properties .mod .lock".split())
THIRD_PARTY = {"node_modules", "vendor"}
TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "testdata", "fixtures"}
TEST_NAME = re.compile(r"^test_|^tests?\.\w+$|_test\.\w+$|_spec\.\w+$|\.(test|spec)\.\w+$")
MINIFIED = re.compile(r"\.min\.\w+$")
# Only used when git cannot list the files.
BUILD_FOLDERS = {"dist", "build", "target", "coverage", "__pycache__", "venv"}
# File names go into a document that agents read, so names that could carry text are not printed.
SAFE_NAME = re.compile(r"[\w.@+\[\]()/-]{1,160}")
MAX_BYTES = 1_000_000
LISTED_NEW_FILES = 20
OWN_NAME = "map_check.py"
OWN_MARK = b"Part of archwright: https://github.com/DimathJayasinghe/archwright"
HEADER_BYTES = 4096
# A shorter block is too common to prove that the same code now lives in another file.
CROSS_FILE_MINIMUM = 3


class MapError(Exception):
    pass


def shown(name: str) -> str:
    return name if SAFE_NAME.fullmatch(name.replace(":", "")) else ascii(name)


def inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # another drive
        return False


def find_git(root: str):
    """git from an absolute PATH entry, never one that sits in the project or the current folder."""
    avoid = (root, os.path.realpath(os.getcwd()))
    names = ("git.exe", "git") if os.name == "nt" else ("git",)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for name in names if os.path.isabs(folder) else ():
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK) \
                    and not any(inside(os.path.realpath(candidate), base) for base in avoid):
                return candidate
    return None


def git_files(root: str, *which: str) -> list[str]:
    git = find_git(root)
    if not git:
        return []
    # A repository's own settings can name programs that git would run: a file watcher
    # (core.fsmonitor), hooks, or a transport used to fetch a missing object. All are switched off.
    command = [git, "-C", root, "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
               "ls-files", "-z", *which]
    environment = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    try:
        output = subprocess.run(command, capture_output=True, check=True, env=environment).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return [name.decode("utf-8", "surrogateescape") for name in output.split(b"\0") if name]


def walked_files(root: str) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in THIRD_PARTY | BUILD_FOLDERS
                   and (not d.startswith(".") or d == ".github")]
        found += [os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
                  for name in files]
    return found


def is_own_copy(path: str) -> bool:
    """A project keeps a copy of this script for its CI. That copy is not part of its architecture.

    The copy may come from another version, so it is known by the line in its header, not its bytes.
    """
    try:
        with open(path, "rb") as handle:
            return OWN_MARK in handle.read(HEADER_BYTES)
    except OSError:
        return False


def significant(lines: list[str], first: int, last: int) -> list[tuple[int, str]]:
    return [(number, lines[number - 1]) for number in range(first, min(last, len(lines)) + 1)
            if lines[number - 1].strip()]


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def block_hash(texts: list[str]) -> str:
    """Hash a block without the indentation all its lines share, so that moving or re-indenting the
    whole block is not a change, but moving one line out of an `if` is."""
    margin = os.path.commonprefix([text[:len(text) - len(text.lstrip())] for text in texts])
    return short_hash("\n".join(text[len(margin):].rstrip() for text in texts))


def entry_for(lines: list[str], first: int, last: int):
    texts = [text for _, text in significant(lines, first, last)]
    if not texts:
        return None
    return {"head": short_hash(texts[0].strip()), "lines": len(texts), "hash": block_hash(texts)}


def places(lines: list[str], entry: dict) -> list[tuple[int, int]]:
    body = significant(lines, 1, len(lines))
    found = []
    for start in range(len(body) - entry["lines"] + 1):
        if short_hash(body[start][1].strip()) != entry["head"]:
            continue
        window = body[start:start + entry["lines"]]
        if block_hash([text for _, text in window]) == entry["hash"]:
            found.append((window[0][0], window[-1][0]))
    return found


def split_cite(cite: str) -> tuple[str, int, int]:
    path, _, span = cite.rpartition(":")
    first, _, last = span.partition("-")
    return path, int(first), int(last or first)


def make_cite(path: str, first: int, last: int) -> str:
    return f"{path}:{first}" if first == last else f"{path}:{first}-{last}"


class Repository:
    def __init__(self, root: str):
        self.root = os.path.realpath(root)
        tracked = git_files(self.root)
        self.files = set(tracked or walked_files(self.root))
        # Present but not committed, and not ignored: known when recording, so that the files of a
        # setup made just before are not reported as new on the first run after the commit.
        self.uncommitted = set(git_files(self.root, "--others", "--exclude-standard")) if tracked else set()
        self._lines = {}

    def problem(self, name: str):
        """Why a cited path cannot be used, or None."""
        if os.path.isabs(name) or "\\" in name or ".." in name.split("/"):
            return "the path must be relative and stay inside the repository"
        base = name.rsplit("/", 1)[-1]
        if (base == ".env" or base.startswith(".env.")) and \
                not base.endswith((".example", ".sample", ".template")):
            return "environment files are not read"
        if name not in self.files:
            return "no such file, or git does not track it (git add it first)"
        if not inside(os.path.realpath(os.path.join(self.root, name)), self.root):
            return "the file is a link that leaves the repository"
        return None

    def lines(self, name: str):
        if name not in self._lines:
            self._lines[name] = self._read(name)
        return self._lines[name]

    def _read(self, name: str):
        if self.problem(name):
            return None
        path = os.path.join(self.root, name)
        try:
            info = os.stat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                return None
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            return None
        if b"\0" in data:
            return None
        return data.decode("utf-8-sig", "replace").replace("\r\n", "\n").split("\n")

    def source_files(self, uncommitted: bool = False) -> list[str]:
        """Files worth listing on a map: code and configuration, not tests or other people's code."""
        found = []
        for name in sorted(self.files | self.uncommitted if uncommitted else self.files):
            *folders, base = name.split("/")
            if set(folders) & (THIRD_PARTY | TEST_FOLDERS) or TEST_NAME.search(base) or MINIFIED.search(base):
                continue
            if base not in SOURCE_NAMES and os.path.splitext(base)[1].lower() not in SOURCE_EXTENSIONS:
                continue
            path = os.path.join(self.root, name)
            if os.path.isfile(path) and not (base == OWN_NAME and is_own_copy(path)):
                found.append(name)
        return found

    def record(self, cite: str) -> dict:
        """The lock entry for a citation as the code is now. Raises when it cannot be relied on."""
        if not CITE.fullmatch(cite):
            raise MapError(f"{ascii(cite)}: write each citation as `path:first-last` in backticks, "
                           "separated by commas")
        path, first, last = split_cite(cite)
        problem = self.problem(path)
        if problem:
            raise MapError(f"{shown(cite)}: {problem}")
        lines = self.lines(path)
        if lines is None:
            raise MapError(f"{shown(cite)}: not a readable text file under {MAX_BYTES} bytes")
        total = len(lines) - (1 if lines[-1] == "" else 0)
        entry = entry_for(lines, first, last) if 1 <= first <= last <= total else None
        if entry is None:
            raise MapError(f"{shown(cite)}: no code at those lines; the file has {total}")
        count = len(places(lines, entry))
        if count != 1:
            raise MapError(f"{shown(cite)}: that block appears {count} times in the file; "
                           "cite a longer range")
        if any(places(self.lines(other) or [], entry) for other in self.source_files() if other != path):
            entry["twin"] = True  # another file has the same code, so a move cannot be told apart
        return entry

    def locate(self, cite: str, entry: dict) -> tuple[str, str]:
        """('fresh'|'moved'|'stale', the citation that now points at the recorded code)."""
        path, first, last = split_cite(cite)
        lines = self.lines(path)
        if lines is not None:
            now = entry_for(lines, first, last)
            if now and all(now[key] == entry[key] for key in now):
                return "fresh", cite
            found = places(lines, entry)
            if found:
                return ("moved", make_cite(path, *found[0])) if len(found) == 1 else ("stale", cite)
        if entry["lines"] >= CROSS_FILE_MINIMUM and not entry.get("twin"):
            # The new path is written into the map, so only a plain file name is followed.
            hits = [(other, place) for other in self.source_files()
                    if other != path and SAFE_NAME.fullmatch(other)
                    for place in places(self.lines(other) or [], entry)]
            if len(hits) == 1:
                return "moved", make_cite(hits[0][0], *hits[0][1])
        return "stale", cite


def looks_like_file(path: str) -> bool:
    """Tell `app/a.py:3` from an address such as `redis:6379`."""
    base = path.rsplit("/", 1)[-1]
    return "/" in path or base in SOURCE_NAMES or base.startswith(".") \
        or os.path.splitext(base)[1].lower() in CITED_EXTENSIONS


def mentions(text: str) -> list[str]:
    return [match.group(0) for match in CITE.finditer(text) if looks_like_file(match.group(1))]


def span_cites(inner: str):
    """The full citations in one pair of backticks, or None when it cannot be read."""
    found = []
    for item in (part.strip() for part in inner.split(",")):
        if CITE.fullmatch(item):
            found.append(item)
        elif found and RANGE.fullmatch(item):
            found.append(f"{found[-1].rpartition(':')[0]}:{item}")
        else:
            return None
    return found


def cites_in(line: str) -> list[str]:
    """The citations on one line. One that cannot be read is returned too, as text that no lock entry
    matches, so that it is reported instead of passing as checked."""
    found = []
    for match in SPAN.finditer(line):
        inner = match.group(1)
        if not mentions(inner):
            continue
        found += span_cites(inner) or [inner]
    return found + [f"unquoted {mention}" for mention in mentions(SPAN.sub(" ", line))]


def cited_lines(lines: list[str]):
    """(index, citations) for every line of the map outside code fences and the banner."""
    fenced = False
    for index, line in enumerate(lines):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and not line.startswith(BANNER):
            cites = cites_in(line)
            if cites:
                yield index, cites


def rewrite(line: str, moved: dict) -> str:
    """Point citations of moved blocks at their new lines. Other citations are left as written."""
    def inside_backticks(span):
        cites = span_cites(span.group(1))
        if not cites or not any(cite in moved for cite in cites):
            return span.group(0)
        return "`" + ", ".join(moved.get(cite, cite) for cite in cites) + "`"
    return SPAN.sub(inside_backticks, line)


def all_cites(lines: list[str]) -> list[str]:
    return list(dict.fromkeys(cite for _, cites in cited_lines(lines) for cite in cites))


def add_mark(line: str, mark: str) -> str:
    """Put the mark inside the last cell of a table row, or at the end of any other line."""
    text = line.rstrip()
    closing = "|" if text.startswith("|") or (text.lstrip().startswith("|") and text.endswith("|")) else ""
    if closing and text.endswith("|"):
        text = text[:-1]
    else:
        closing = ""
    content = text.rstrip()
    return content + mark + text[len(content):] + closing


def set_banner(lines: list[str], banner: str) -> list[str]:
    lines = list(lines)
    for index, line in enumerate(lines):
        if line.startswith(BANNER):
            del lines[index]
            if index == 0 and lines and lines[0] == "":
                del lines[0]
            elif index and lines[index - 1] == "":
                del lines[index - 1]
            break
    if not banner:
        return lines
    if lines and lines[0].startswith("#"):
        rest = lines[1:]
        if not rest or rest[0] != "":
            rest = [""] + rest
        return [lines[0], "", banner] + rest
    return [banner, ""] + lines


def banner_text(stale: int, unchecked: int, new_files: list[str]) -> str:
    if not (stale or unchecked or new_files):
        return ""
    text = f"{BANNER} Rows marked STALE cite code that changed after they were recorded."
    if unchecked:
        text += " Rows marked UNCHECKED have not been recorded."
    if new_files:
        safe = [name for name in new_files if SAFE_NAME.fullmatch(name)]
        listed = [f"`{name}`" for name in safe[:LISTED_NEW_FILES]]
        if len(safe) > LISTED_NEW_FILES:
            listed.append(f"{len(safe) - LISTED_NEW_FILES} more")
        if len(new_files) > len(safe):
            listed.append(f"{len(new_files) - len(safe)} with an unusual name")
        text += f" Files added since then that this map does not cover: {', '.join(listed)}."
    return text + " Unmarked rows are not verified, and the diagram may describe stale rows."


class Map:
    def __init__(self, root: str, path: str):
        self.path = path
        self.lock_path = os.path.splitext(path)[0] + ".lock.json"
        for name in (self.path, self.lock_path):
            if not inside(os.path.realpath(name), os.path.realpath(root)):
                raise MapError(f"{shown(name)}: outside the repository; check --root")
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError as error:
            raise MapError(f"cannot read the map: {error}")
        self.bom = data.startswith(b"\xef\xbb\xbf")
        self.newline = "\r\n" if b"\r\n" in data else "\n"
        self.text = data.decode("utf-8-sig")
        self.lines = self.text.replace("\r\n", "\n").split("\n")

    def render(self, lines: list[str]) -> str:
        return self.newline.join(lines)

    def read_lock(self):
        try:
            with open(self.lock_path, "rb") as handle:
                return handle.read().decode("utf-8")
        except FileNotFoundError:
            return None

    def lock(self) -> dict:
        text = self.read_lock()
        if text is None:
            raise MapError(f"no lock file at {shown(self.lock_path)}; run stamp first")
        try:
            lock = json.loads(text)
            version = lock["version"]
            if isinstance(version, int) and version > 1:
                raise MapError(f"{shown(self.lock_path)} was written by a newer version of map_check.py; "
                               "replace this copy of the script with that one")
            if version != 1 or not isinstance(lock["cites"], dict) \
                    or not isinstance(lock["files"], list) \
                    or not all(isinstance(name, str) for name in lock["files"] + lock.get("ignore", [])):
                raise ValueError("unknown format")
            for entry in lock["cites"].values():
                if not (isinstance(entry["head"], str) and isinstance(entry["hash"], str)
                        and isinstance(entry["lines"], int) and entry["lines"] > 0):
                    raise ValueError("bad entry")
        except (ValueError, KeyError, TypeError) as error:
            raise MapError(f"{shown(self.lock_path)} is damaged ({error}); restore it from git")
        return lock

    def write_map(self, text: str) -> None:
        write_file(self.path, (b"\xef\xbb\xbf" if self.bom else b"") + text.encode("utf-8"))


def lock_text(lock: dict) -> str:
    """One entry to a line, sorted, so that a review of the diff shows what was accepted."""
    cites = ",\n".join(f"  {json.dumps(cite)}: {json.dumps(lock['cites'][cite], sort_keys=True)}"
                       for cite in sorted(lock["cites"]))
    files = ",\n".join(f"  {json.dumps(name)}" for name in sorted(set(lock["files"])))
    return (f'{{\n "version": 1,\n "ignore": {json.dumps(sorted(set(lock.get("ignore", []))))},\n'
            f' "cites": {{\n{cites}\n }},\n "files": [\n{files}\n ]\n}}\n')


def write_file(path: str, data: bytes) -> None:
    path = os.path.realpath(path)
    mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".map-")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


class Review:
    """What the map should say now, given what was recorded."""

    def __init__(self, repo: Repository, document: Map, lock: dict):
        plain = [line.replace(STALE, "").replace(UNCHECKED, "") for line in document.lines]
        cites = all_cites(plain)
        results = {cite: repo.locate(cite, lock["cites"][cite]) if cite in lock["cites"]
                   else ("unchecked", cite) for cite in cites}
        held = {cite for cite, (status, _) in results.items() if status in ("stale", "unchecked")}
        for cite, (status, new) in results.items():
            if status == "moved" and new in held:  # two rows would share one citation
                results[cite] = ("stale", cite)
        self.stale = [cite for cite in cites if results[cite][0] == "stale"]
        self.unchecked = [cite for cite in cites if results[cite][0] == "unchecked"]
        self.moved = {cite: new for cite, (status, new) in results.items() if status == "moved"}
        for index, found in list(cited_lines(plain)):
            line = rewrite(plain[index], self.moved)
            states = {results[cite][0] for cite in found}
            if "stale" in states:
                line = add_mark(line, STALE)
            elif "unchecked" in states:
                line = add_mark(line, UNCHECKED)
            plain[index] = line
        known = set(lock["files"])
        ignored = lock.get("ignore", [])
        self.new_files = [name for name in repo.source_files() if name not in known
                          and not any(name == entry or name.startswith(entry + "/") for entry in ignored)]
        banner = banner_text(len(self.stale), len(self.unchecked), self.new_files)
        self.map_text = document.render(set_banner(plain, banner))
        self.lock_text = lock_text({
            "cites": {self.moved.get(cite, cite): lock["cites"][cite]
                      for cite in cites if cite in lock["cites"]},
            "files": lock["files"], "ignore": lock.get("ignore", [])})

    def outstanding(self) -> int:
        return len(self.stale) + len(self.unchecked) + len(self.new_files)

    def summary(self) -> str:
        lines = [f"stale: {len(self.stale)}, not recorded: {len(self.unchecked)}, "
                 f"new files: {len(self.new_files)}, blocks moved: {len(self.moved)}"]
        lines += [f"  stale      {shown(cite)}" for cite in self.stale]
        lines += [f"  unchecked  {shown(cite)}" for cite in self.unchecked]
        lines += [f"  new file   {shown(name)}" for name in self.new_files]
        return "\n".join(lines)


def save(document: Map, review: Review) -> None:
    if review.map_text != document.text:
        document.write_map(review.map_text)
    if review.lock_text != document.read_lock():
        write_file(document.lock_path, review.lock_text.encode("utf-8"))


def stamp(repo: Repository, document: Map, ignore: list[str]) -> int:
    if os.path.lexists(document.lock_path):
        raise MapError(f"{shown(document.lock_path)} exists and stamp runs once, so that it cannot "
                       "wipe marks nobody reviewed. After reviewing a row, use accept.")
    cites = all_cites(document.lines)
    if not cites:
        raise MapError("no citations found; write them as `path:first-last`")
    entries, problems = {}, []
    for cite in cites:
        try:
            entries[cite] = repo.record(cite)
        except MapError as error:
            problems.append(str(error))
    if problems:
        raise MapError("these citations cannot be recorded:\n  " + "\n  ".join(problems))
    files = repo.source_files(uncommitted=True)
    ignore = [entry.replace("\\", "/").strip("/") for entry in ignore]
    lock = {"cites": entries, "files": files, "ignore": ignore}
    write_file(document.lock_path, lock_text(lock).encode("utf-8"))
    print(f"recorded {len(entries)} citations and {len(files)} source files in "
          f"{shown(document.lock_path)}")
    return 0


def accept(repo: Repository, document: Map, targets: list[str]) -> int:
    lock = document.lock()
    review = Review(repo, document, lock)
    cites = all_cites([line.replace(STALE, "").replace(UNCHECKED, "") for line in document.lines])
    for target in (target.strip("`") for target in targets):
        if target in cites:
            lock["cites"][target] = repo.record(target)
            lock["files"].append(split_cite(target)[0])
        elif target in review.new_files:
            lock["files"].append(target)
        else:
            raise MapError(f"{shown(target)}: not a citation in the map and not a listed new file")
    review = Review(repo, document, lock)
    save(document, review)
    print(review.summary())
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["stamp", "mark", "check", "accept"])
    parser.add_argument("map", help="the architecture map, a markdown file")
    parser.add_argument("targets", nargs="*", help="for accept")
    parser.add_argument("--root", help="repository root (default: the current folder)")
    parser.add_argument("--ignore", action="append", default=[], metavar="PATH",
                        help="for stamp: a folder or file whose additions are never listed")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    if (args.command == "accept") != bool(args.targets):
        parser.error("accept needs at least one target; the other commands take none")
    if args.ignore and args.command != "stamp":
        parser.error("--ignore is recorded by stamp; edit the lock file to change it later")
    try:
        root = args.root or "."
        document = Map(root, args.map)
        repo = Repository(root)
        if args.command == "stamp":
            return stamp(repo, document, args.ignore)
        if args.command == "accept":
            return accept(repo, document, args.targets)
        review = Review(repo, document, document.lock())
        print(review.summary())
        if args.command == "mark":
            save(document, review)
            return 1 if review.outstanding() else 0
        if review.map_text == document.text and review.lock_text == document.read_lock():
            print("the marks in the map match the code")
            return 0
        command = f"python3 {sys.argv[0]} mark {args.map}" + (f" --root {args.root}" if args.root else "")
        print(f"the marks in the map are out of date; run: {command}")
        return 1
    except (MapError, OSError, ValueError) as error:  # ValueError: undecodable text, absurd numbers
        print(f"map_check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
