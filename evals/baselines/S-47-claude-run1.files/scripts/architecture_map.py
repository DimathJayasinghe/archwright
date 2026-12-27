#!/usr/bin/env python3
"""Keep docs/ARCHITECTURE.md in step with the code. Standard library only.

  python3 scripts/architecture_map.py            check; exit 1 if the map is stale
  python3 scripts/architecture_map.py --staged   check what is staged (pre-commit hook)
  python3 scripts/architecture_map.py --write    refresh the generated section

Every file outside IGNORED is fingerprinted, so any code change makes the check fail until
someone runs --write, which lists the hand-written lines to re-read.
"""
import ast
import hashlib
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = "docs/ARCHITECTURE.md"
BEGIN = "<!-- BEGIN GENERATED: scripts/architecture_map.py --write -->"
END = "<!-- END GENERATED -->"
IGNORED = re.compile(r"^(docs/|\.github/|\.githooks/|scripts/architecture_map\.py$)|\.md$|^\.gitignore$"
                     r"|(^|/)(__pycache__|\.?venv|\.env)(/|$)")
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
SQL_TABLE = re.compile(r"\b(FROM|JOIN|INTO|UPDATE)\s+([a-z_]+)")
FINGERPRINT = re.compile(r"^\| `([^`]+)` \|.*\| `([0-9a-f]{12})` \|$", re.M)


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def load(staged):
    """Return {path: bytes} from the index, or from the working tree including untracked files."""
    flags = [] if staged else ["--cached", "--others", "--exclude-standard"]
    paths = sorted(set(git("ls-files", "-z", *flags).decode().split("\0")) - {""})
    if staged:
        return {p: git("show", f":{p}") for p in paths}
    return {p: (ROOT / p).read_bytes() for p in paths if (ROOT / p).is_file()}


def text_of(node):
    """Literal text of a string or f-string; interpolated values are dropped."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(text_of(part) for part in node.values)
    return ""


def called(node):
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def routes(function):
    for deco in function.decorator_list:
        if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.args):
            continue
        name = deco.func.attr
        if name in HTTP_METHODS:
            yield name.upper(), text_of(deco.args[0])
        elif name == "route":
            methods = next((k.value for k in deco.keywords if k.arg == "methods"), None)
            yield (", ".join(text_of(e) for e in methods.elts) if methods else "GET"), text_of(deco.args[0])


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(row) + " |" for row in rows])


def generate(files):
    modules, endpoints, access, env = [], [], {}, []
    for path, data in files.items():
        if IGNORED.search(path):
            continue
        imports = set()
        if path.endswith(".py"):
            tree = ast.parse(data, path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level:
                    imports.update([node.module] if node.module else [a.name for a in node.names])
                if isinstance(node, ast.Call) and node.args and (
                        called(node) == "getenv" or ast.unparse(node.func) == "os.environ.get"):
                    env.append((f"`{text_of(node.args[0])}`", f"`{path}`"))
                if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "os.environ":
                    env.append((f"`{text_of(node.slice)}`", f"`{path}`"))
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                where = f"`{path}` `{node.name}`"
                calls = {called(n) for n in ast.walk(node) if isinstance(n, ast.Call)}
                for method, url in routes(node):
                    endpoints.append((method, f"`{url}`", where, "yes" if "current_user" in calls else "**no**"))
                for n in ast.walk(node):
                    for verb, name in SQL_TABLE.findall(text_of(n)):
                        kind = "written by" if verb in ("INTO", "UPDATE") else "read by"
                        access.setdefault(name, {}).setdefault(kind, set()).add(where)
        modules.append((f"`{path}`", ", ".join(f"`{i}`" for i in sorted(imports)) or "-",
                        f"`{hashlib.sha256(data).hexdigest()[:12]}`"))

    tables = []
    for path, data in files.items():
        if path.endswith(".sql"):
            for name, body in re.findall(r"CREATE TABLE\s+(\w+)\s*\((.*?)\);", data.decode(), re.S | re.I):
                use = access.get(name, {})
                tables.append((f"`{name}`",
                               ", ".join(f"`{r}`" for r in re.findall(r"REFERENCES\s+(\w+)", body, re.I)) or "-",
                               ", ".join(sorted(use.get("read by", []))) or "-",
                               ", ".join(sorted(use.get("written by", []))) or "**nothing**"))
    return "\n\n".join([
        BEGIN,
        "### Files", table(("File", "Imports from this package", "Fingerprint"), modules),
        "### HTTP endpoints", table(("Method", "Path", "Handler", "Calls `current_user`"), sorted(endpoints, key=lambda e: e[1:])),
        "### Tables", table(("Table", "References", "Read by", "Written by"), tables),
        "### Environment variables", table(("Variable", "Read in"), sorted(set(env))),
        END])


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--check"
    if mode not in ("--check", "--staged", "--write") or len(sys.argv) > 2:
        sys.exit(__doc__)
    files = load(mode == "--staged")
    if DOC not in files:
        sys.exit(f"{DOC} is missing")
    doc = files[DOC].decode()
    if doc.count(BEGIN) != 1 or doc.count(END) != 1:
        sys.exit(f"{DOC}: the generated-section markers are missing or duplicated")
    start, stop = doc.index(BEGIN), doc.index(END) + len(END)
    old, new = doc[start:stop], generate(files)
    before, after = dict(FINGERPRINT.findall(old)), dict(FINGERPRINT.findall(new))
    changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))

    # Hand-written lines: which mention a changed file, and which name a file that is gone?
    review, broken = [], []
    in_generated = False
    for number, line in enumerate(doc.splitlines(), 1):
        in_generated = in_generated or line == BEGIN
        if not in_generated:
            mentioned = set(re.findall(r"`([\w./-]+\.(?:py|sql|md)|Dockerfile)`", line))
            if mentioned & set(changed):
                review.append(f"  {DOC}:{number}: {line}")
            broken += [f"{DOC}:{number}: names `{p}`, which does not exist" for p in sorted(mentioned - files.keys())]
        in_generated = in_generated and line != END

    if mode == "--write" and old != new:
        (ROOT / DOC).write_text(doc[:start] + new + doc[stop:])
        print(f"Updated {DOC}. Changed files: {', '.join(changed) or 'none'}")
        if review:
            print("Re-read these hand-written lines and correct any that are no longer true:")
            print("\n".join(review))
    elif old != new:
        print(f"{DOC} is out of date. Changed files: {', '.join(changed) or 'none (generated section edited)'}")
        print("Run: python3 scripts/architecture_map.py --write   then re-read the lines it lists.")
    if broken:
        print("\n".join(broken))
    if broken or (old != new and mode != "--write"):
        sys.exit(1)
    if old == new:
        print(f"{DOC} matches the code.")


if __name__ == "__main__":
    main()
