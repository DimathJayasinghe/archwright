"""The map check on the small eval fixture, against an expectation written before it was first run.

`evals/fixtures/repair-desk` is the project the map was written for, and `map-stale-small` is the same
project after planted changes (see `evals/map-kill-test.md`).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FIXTURES = os.path.join(ROOT, "evals", "fixtures")
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "map_check.py")
MAP = "docs/architecture-map.md"

STALE = {
    "app/__init__.py:8-14", "app/__init__.py:13", "app/auth.py:21-36", "app/auth.py:33",
    "app/workorders.py:16-60", "app/workorders.py:58-59", "app/attachments.py:12-28",
    "app/attachments.py:19-20", "app/attachments.py:28", "app/webhooks.py:9-19",
    "app/notify.py:7-11", "app/notify.py:9-11", "app/config.py:6",
}
MOVED = {
    "app/workorders.py:19-23": "app/workorders.py:13-17",
    "app/workorders.py:53-57": "app/workorders.py:47-51",
    "app/notify.py:8": "app/notify.py:5",
    "app/webhooks.py:16-18": "app/webhooks.py:18-20",
}
NEW_FILES = ["app/billing.py", "app/references.py"]
MARKED_LINES = 14  # seven parts, six connections, one note


class SmallFixtureTest(unittest.TestCase):
    def test_marks_what_changed_and_follows_what_only_moved(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            skip = shutil.ignore_patterns("__pycache__", "CONTRIBUTING.md")
            shutil.copytree(os.path.join(FIXTURES, "repair-desk"), repo, ignore=skip)
            planted = os.path.join(FIXTURES, "map-stale-small")
            os.makedirs(os.path.join(repo, "docs"))
            shutil.copy(os.path.join(planted, *MAP.split("/")), os.path.join(repo, *MAP.split("/")))

            def git(*arguments):
                subprocess.run(["git", "-C", repo, *arguments], check=True, capture_output=True)

            def check(command):
                return subprocess.run([sys.executable, SCRIPT, command, MAP], cwd=repo, text=True,
                                      capture_output=True)

            git("init", "-q")
            git("add", "-A")
            stamped = check("stamp")
            self.assertEqual(stamped.returncode, 0, stamped.stderr)

            shutil.rmtree(os.path.join(repo, "app"))
            shutil.copytree(planted, repo, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "docs"))
            git("add", "-A")
            marked = check("mark")
            self.assertEqual(marked.returncode, 1, marked.stdout + marked.stderr)

            def reported(kind):
                return {line.split()[-1] for line in marked.stdout.splitlines()
                        if line.startswith(f"  {kind} ")}

            self.assertEqual(reported("stale"), STALE)
            self.assertEqual(sorted(reported("new file")), NEW_FILES)
            with open(os.path.join(repo, *MAP.split("/")), encoding="utf-8") as handle:
                text = handle.read()
            self.assertEqual(sum("**STALE: cited code changed**" in line for line in text.splitlines()),
                             MARKED_LINES)
            for old, new in MOVED.items():
                self.assertNotIn(old, text)
                self.assertIn(new, text)
            self.assertEqual(check("check").returncode, 0)


if __name__ == "__main__":
    unittest.main()
