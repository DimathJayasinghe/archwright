import json
import re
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
    return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True, encoding="utf-8")


class ScoreTests(unittest.TestCase):
    def test_total_with_default_weights(self):
        self.assertEqual(S.total([5, 4, 4, 4, 4, 5], S.DEFAULT_WEIGHTS), 44.0)
        self.assertEqual(S.total([4, 4, 4, 3, 3, 4], S.DEFAULT_WEIGHTS), 38.0)

    def test_decimal_total_is_exact(self):
        weights = S.parse_weights("3,2,2,1.5,0.5,1")
        self.assertEqual(S.total([5, 4, 4, 4, 4, 5], weights), 44)

    def test_ratings(self):
        self.assertEqual(S.rating(44), "strong fit")
        self.assertEqual(S.rating(35), "acceptable")
        self.assertEqual(S.rating(26), "poor fit")

    def test_weights_must_sum_to_ten(self):
        with self.assertRaises(ValueError):
            S.parse_weights("3,2,2,1.5,0.5,2")

    def test_rejects_non_finite_and_non_positive_weights(self):
        for text in ("nan,2,2,1.5,0.5,1", "inf,2,2,1.5,0.5,1", "-3,2,2,1.5,0.5,1",
                     "3,2,2,1.5,0.5", "3,2,2,1.5,0.5,1,1"):
            with self.assertRaises(ValueError, msg=text):
                S.parse_weights(text)

    def test_normalize_makes_scaling_explicit(self):
        weights = S.parse_weights("6,4,4,3,1,2", normalize=True)
        self.assertEqual(weights, S.parse_weights("3,2,2,1.5,0.5,1"))
        self.assertEqual(sum(weights), 10)
        r = run("--weights", "6,4,4,3,1,2", "--normalize", stdin="A: 5 4 4 4 4 5\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("normalized weights: fit 3, ops 2", r.stderr)

    def test_rejects_out_of_range_score(self):
        with self.assertRaises(ValueError):
            S.parse_rows(["x: 5 4 4 4 4 6"])

    def test_rejects_malformed_rows(self):
        for lines in (["x: 5 4 4 4 4"], ["x: 5 4 4 4 4 5.5"], ["x: 5 4 4 4 4 y"],
                      [": 5 4 4 4 4 5"], ["x: 5 4 4 4 4 5", "x: 5 4 4 4 4 5"]):
            with self.assertRaises(ValueError, msg=lines):
                S.parse_rows(lines)

    def test_pipe_rows_are_accepted(self):
        rows = S.parse_rows(["Managed PG | 5 | 4 | 4 | 4 | 4 | 5"])
        self.assertEqual(rows, [("Managed PG", [5, 4, 4, 4, 4, 5])])

    def test_rounding_is_half_up(self):
        weights = S.parse_weights("2.25,2.25,2,1.5,1,1")
        value = S.total([5, 4, 4, 4, 4, 4], weights)
        self.assertEqual(value, S.total([5, 4, 4, 4, 4, 4], weights))
        self.assertEqual(S.format_total(value), "42.3")

    def test_ties_are_deterministic_and_marked(self):
        rows = [("Beta", [5, 4, 4, 4, 4, 5]), ("Alpha", [5, 4, 4, 4, 4, 5])]
        out = S.render(rows, S.DEFAULT_WEIGHTS)
        self.assertLess(out.index("Alpha"), out.index("Beta"))
        self.assertIn("Top (tie)", out)
        self.assertIn("Tied at 44.0: Alpha, Beta", out)

    def test_json_record_is_traceable(self):
        r = run("--json", "--role", "db", stdin="Managed: 5 4 4 4 4 5\nSelf-run: 5 1 2 5 5 4\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        record = json.loads(r.stdout)
        self.assertEqual(record["weights"], ["3", "2", "2", "1.5", "0.5", "1"])
        top = record["records"][0]
        self.assertEqual((top["rank"], top["name"], top["display_total"], top["total"]),
                         (1, "Managed", "44.0", "44"))
        self.assertEqual(top["scores"], {"fit": 5, "ops": 4, "rel": 4, "cost": 4, "lock": 4, "team": 5})

    def test_cli_sorts_and_shows_arithmetic(self):
        r = run("--role", "db", stdin="Self-run: 5 1 2 5 5 4\nManaged: 5 4 4 4 4 5\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[2].startswith("Managed"))
        self.assertIn("= 44", lines[-1])

    def test_cli_bad_input_exits_2(self):
        self.assertEqual(run(stdin="no colon here\n").returncode, 2)

    def test_verify_catches_wrong_total_and_rank(self):
        text = ("weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "1. Managed    5 4 4 4 4 5  44.0 chosen\n"
                "2. Self-run   5 1 2 5 5 4  35.0\n")
        self.assertEqual(S.verify_text(text), [])

    def test_verify_catches_misstated_total(self):
        text = ("weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "Managed    5 4 4 4 4 5  41.5 chosen\n")
        issues = S.verify_text(text)
        self.assertEqual([i.code for i in issues], ["SCORE_MATH"])

    def test_verify_reads_the_total_after_a_working_column(self):
        head = "weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
        right = ("Containers   5 4 4 3 4 4  15 + 8 + 8 + 4.5 + 2 + 4   41.5  chosen\n"
                 "| Functions | 3 | 5 | 4 | 4 | 2 | 3 | 3x3 + 5x2 + 4x2 + 4x1.5 + 2x0.5 + 3x1 = 37.0 |\n")
        self.assertEqual(S.verify_text(head + right), [])
        wrong = "Containers   5 4 4 3 4 4  15 + 8 + 8 + 4.5 + 2 + 4   40.0\n"
        self.assertEqual([i.code for i in S.verify_text(head + wrong)], ["SCORE_MATH"])
        for unfinished in ("15 + 8 + 8", "15 + 8 + 8 + 4.5 + 2 + 10", "15 + 8 + 8 + 4.5 + 2 + 4.5"):
            self.assertEqual(S.verify_text(head + f"Containers   5 4 4 3 4 4  {unfinished}\n"), [], unfinished)

    def test_the_by_hand_table_in_the_reference_is_correct_and_checkable(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "skills", "archwright", "references", "service-selection.md")
        with open(path, encoding="utf-8") as handle:
            section = handle.read().split("## 4.")[1].split("## 5.")[0]
        table = next(b for b in re.findall(r"```text\n(.*?)```", section, re.S) if " Sum " in b)
        rows = [line for line in table.split("\n") if re.search(r"(?:\s+[1-5]){6}\s", line)]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertRegex(row, r"(?:\d+(?:\.\d+)? \+ ){5}\d")
        self.assertEqual(S.verify_text(table), [])
        self.assertEqual([i.code for i in S.verify_text(table.replace("34.5", "33.5"))], ["SCORE_MATH"])

    def test_verify_catches_wrong_rank_order(self):
        text = ("weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "1. Self-run   5 1 2 5 5 4  35.0\n"
                "2. Managed    5 4 4 4 4 5  44.0\n")
        codes = [i.code for i in S.verify_text(text)]
        self.assertIn("SCORE_ORDER", codes)

    def test_verify_catches_chosen_not_highest_within_role(self):
        text = ("weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "db: Managed    5 4 4 4 4 5  44.0 chosen\n"
                "db: Higher     5 5 5 5 5 5  50.0\n")
        codes = [i.code for i in S.verify_text(text)]
        self.assertIn("SCORE_CHOICE", codes)

    def test_verify_is_not_fooled_by_names_ending_in_digits(self):
        text = ("Role: db   weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "PostgreSQL on EC2   5 4 4 4 4 5   44.0   chosen\n"
                "Cloudflare R2      4 5 4 5 4 2   41.5\n")
        self.assertEqual(S.verify_text(text), [])

    def test_verify_accepts_pipe_table(self):
        text = ("| Candidate | Fit | Ops | Rel | Cost | Lock | Team | Total |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| Managed PostgreSQL | 5 | 4 | 4 | 4 | 4 | 5 | 44.0 |\n")
        self.assertEqual(S.verify_text(text), [])

    def test_verify_does_not_compare_across_separate_tables(self):
        text = ("## First table\n"
                "| A | 5 | 5 | 5 | 5 | 5 | 5 | 50 |\n\n"
                "## Second table\n"
                "| B | 2 | 2 | 2 | 2 | 2 | 2 | 20 chosen |\n")
        self.assertEqual(S.verify_text(text), [])
        ranked = ("1. A 4 4 4 4 4 4 40\n\n"
                  "2. B 5 5 5 5 5 5 50\n")
        self.assertEqual(S.verify_text(ranked), [])
        pipe = ("| A | 5 | 5 | 5 | 5 | 5 | 5 | 50 |\n"
                "| B | 2 | 2 | 2 | 2 | 2 | 2 | 20 chosen |\n")
        self.assertEqual([i.code for i in S.verify_text(pipe)], ["SCORE_CHOICE"])

    def test_verify_ignores_negated_chosen_text(self):
        text = ("weights: fit 3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "A   5 5 5 5 5 5  50\n"
                "B   2 2 2 2 2 2  20 not chosen\n")
        self.assertEqual(S.verify_text(text), [])

    def test_verify_weights_accept_exponents_and_reject_negatives(self):
        good = ("weights: fit 3e0, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
                "A   5 4 4 4 4 5  44\n")
        self.assertEqual(S.verify_text(good), [])
        bad = ("weights: fit -3, ops 2, rel 2, cost 1.5, lock 0.5, team 1\n"
               "A   5 4 4 4 4 5  44\n")
        self.assertEqual([i.code for i in S.verify_text(bad)], ["SCORE_WEIGHTS"])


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
