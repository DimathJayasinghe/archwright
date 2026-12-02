import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPTS = os.path.join(ROOT, "skills", "archwright", "scripts")
SCRIPT = os.path.join(SCRIPTS, "score.py")
sys.path.insert(0, SCRIPTS)

import lint_output as L  # noqa: E402
import score as S  # noqa: E402


def run(*args, stdin=""):
    return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True, text=True)


class ScoreTests(unittest.TestCase):
    def test_total_with_default_weights(self):
        self.assertEqual(S.total([5, 4, 4, 4, 4, 5], S.DEFAULT_WEIGHTS), 44.0)
        self.assertEqual(S.total([4, 4, 4, 3, 3, 4], S.DEFAULT_WEIGHTS), 38.0)

    def test_ratings(self):
        self.assertEqual(S.rating(44), "strong fit")
        self.assertEqual(S.rating(35), "acceptable")
        self.assertEqual(S.rating(26), "poor fit")

    def test_weights_must_sum_to_ten(self):
        with self.assertRaises(ValueError):
            S.parse_weights("3,2,2,1.5,0.5,2")

    def test_rejects_out_of_range_score(self):
        with self.assertRaises(ValueError):
            S.parse_rows(["x: 5 4 4 4 4 6"])

    def test_cli_sorts_and_shows_arithmetic(self):
        r = run("--role", "db", stdin="Self-run: 5 1 2 5 5 4\nManaged: 5 4 4 4 4 5\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[2].startswith("Managed"))
        self.assertIn("= 44", lines[-1])

    def test_cli_bad_input_exits_2(self):
        self.assertEqual(run(stdin="no colon here\n").returncode, 2)


class ScoreLintTests(unittest.TestCase):
    def test_flags_wrong_total(self):
        text = "```text\nEmail cloud   4   4   4   3    3    4    41.5   alt\n```\n"
        codes = [f.code for f in L.check_scores(text)]
        self.assertEqual(codes, ["SCORE_MATH"])

    def test_accepts_correct_total(self):
        text = "```text\nManaged PG    5   4   4   4    4    5    44.0   chosen\n```\n"
        self.assertEqual(L.check_scores(text), [])

    def test_uses_stated_weights(self):
        text = ("weights: fit 2, ops 2, rel 2, cost 2, lock 1, team 1\n"
                "Managed PG    5   4   4   4    4    5    43   chosen\n")
        self.assertEqual(L.check_scores(text), [])

    def test_parenthesis_weight_style(self):
        text = ("Fit(3) Ops(2) Rel(2) Cost(1.5) Lock(0.5) Team(1)\n"
                "x   5 5 4 4 3 4 44.5\n")
        self.assertEqual(L.check_scores(text), [])


if __name__ == "__main__":
    unittest.main()
