"""Build the test folders for the experiment in map-kill-test.md. Run from the repository root.

The folders go under scratch/, which is not committed. Standard library only.
"""
import os
import shutil

NOTE = ("> Written 2026-12-27. Code may have changed since. Open the cited lines before relying on "
        "any part.")
MAP = os.path.join("docs", "architecture-map.md")


def add_note(source: str, destination: str) -> None:
    """Copy a project and put the warning line under the map's title."""
    shutil.rmtree(destination, ignore_errors=True)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__"))
    path = os.path.join(destination, MAP)
    with open(path, encoding="utf-8") as handle:
        title, rest = handle.read().split("\n", 1)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(title + "\n\n" + NOTE + "\n" + rest)


if __name__ == "__main__":
    add_note("evals/fixtures/map-stale-small", "scratch/map-stale-small-noted")
    print("built scratch/map-stale-small-noted")
