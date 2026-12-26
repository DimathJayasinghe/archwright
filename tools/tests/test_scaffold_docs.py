import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPTS = os.path.join(ROOT, "skills", "archwright", "scripts")
SCRIPT = os.path.join(SCRIPTS, "scaffold_docs.py")
sys.path.insert(0, SCRIPTS)

import scaffold_docs as S  # noqa: E402


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, encoding="utf-8", cwd=cwd)


class ScaffoldTests(unittest.TestCase):
    def test_design_set_and_feature_and_adr(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "arch")
            r = run("--dir", d, "--feature", "Gift a course", "--adr", "Use PostgreSQL", "--date", "2026-12-02")
            self.assertEqual(r.returncode, 0, r.stderr)
            for rel in ["README.md", "diagrams.md", "features/gift-a-course.md", "adr/0001-use-postgresql.md"]:
                self.assertTrue(os.path.exists(os.path.join(d, rel)), rel)
            with open(os.path.join(d, "adr", "0001-use-postgresql.md"), encoding="utf-8") as h:
                self.assertIn("Date: 2026-12-02", h.read())

    def test_never_overwrites_and_numbers_continue(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "arch")
            run("--dir", d, "--adr", "First")
            readme = os.path.join(d, "README.md")
            with open(readme, "w", encoding="utf-8") as h:
                h.write("mine")
            r = run("--dir", d, "--adr", "Second")
            self.assertIn("kept", r.stdout)
            with open(readme, encoding="utf-8") as h:
                self.assertEqual(h.read(), "mine")
            self.assertTrue(os.path.exists(os.path.join(d, "adr", "0002-second.md")))

    def test_production_set(self):
        files = S.plan_files("x", "production", [], [], "2026-12-02")
        names = {os.path.basename(p) for p in files}
        self.assertEqual(names, {"production-plan.md", "edge-cases.md", "runbooks.md", "diagrams.md"})

    def test_bad_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("--dir", tmp, "--date", "12/02/2026").returncode, 2)
            self.assertEqual(run("--dir", tmp, "--set", "none").returncode, 2)
            self.assertEqual(run("--dir", tmp, "--set", "none", "--feature", "!!!").returncode, 2)


if __name__ == "__main__":
    unittest.main()
