"""The helper scripts must read and write UTF-8 whatever the platform's pipe encoding is.

Windows pipes default to a legacy code page before Python 3.15. PYTHONIOENCODING reproduces that here.
"""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SKILL = os.path.join(ROOT, "skills", "archwright")


def run(script, *args, stdin=""):
    env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    return subprocess.run([sys.executable, os.path.join(SKILL, "scripts", script), *args],
                          input=stdin.encode("utf-8"), capture_output=True, env=env)


class LegacyPipeEncodingTest(unittest.TestCase):
    def test_diagram_prints_box_lines(self):
        result = run("diagram.py", "stack", stdin="API \u2192 queue\nWorker | DB\n")
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("\u250c", result.stdout.decode("utf-8"))
        self.assertIn("API \u2192 queue", result.stdout.decode("utf-8"))

    def test_lint_reads_piped_answer_like_a_file(self):
        path = os.path.join(SKILL, "assets", "worked-example.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        from_file, from_pipe = run("lint_output.py", path), run("lint_output.py", "-", stdin=text)
        self.assertEqual((from_pipe.returncode, from_pipe.stdout), (from_file.returncode, from_file.stdout),
                         from_pipe.stderr.decode("utf-8", "replace"))

    def test_score_keeps_non_latin_option_names(self):
        result = run("score.py", stdin="Queue \u2190 worker: 5 4 4 3 3 3\n")
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("Queue \u2190 worker", result.stdout.decode("utf-8"))

    def test_napkin_error_names_a_non_latin_key(self):
        result = run("napkin.py", "check", stdin='{"\u2190": 1}')
        self.assertIn("\u2190", (result.stdout + result.stderr).decode("utf-8"))

    def test_scaffold_docs_prints_a_non_latin_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run("scaffold_docs.py", "--dir", os.path.join(tmp, "d\u2192"), "--date", "2026-12-26")
            self.assertNotIn("charmap", result.stderr.decode("utf-8", "replace"))
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
