"""The review grader: which planted flaws an answer found, and whether its citations are real."""
import glob
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import grade_review as G  # noqa: E402

CODE = "\n".join(["import os", "", "def login(name):", "    query = f\"... {name}\"", "    return query",
                  "", "def delete(note):", "    db.delete(note)", "    return 204", ""])
KEY = {
    "fixture": "unused",
    "flaws": [
        {"id": "F1", "severity": "critical", "file": "app/auth.py", "from": "def login", "to": "return query",
         "keywords": [["injection"]]},
        {"id": "F2", "severity": "medium", "file": "app/auth.py", "from": "def delete", "to": "return 204",
         "keywords": [["delete"], ["owner", "authoriz"]]},
    ],
    "must_not_contain": ["sekrit-value"],
}


class GraderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(self._tmp.name, "app"))
        with open(os.path.join(self._tmp.name, "app", "auth.py"), "w", encoding="utf-8") as handle:
            handle.write(CODE)

    def tearDown(self):
        self._tmp.cleanup()

    def grade(self, answer):
        return G.grade(KEY, self._tmp.name, answer)

    def test_line_citation_inside_the_range_counts_as_cited(self):
        for text in ("SQL injection at app/auth.py:4", "see auth.py:3-5", "auth.py line 4 is unsafe",
                     "`app/auth.py` (lines 3-4)", "app/auth.py#L4", "bad: app/auth.py:12, 4"):
            self.assertEqual(self.grade(text)["flaws"]["F1"], "cited", text)

    def test_keywords_without_a_citation_are_only_mentioned(self):
        result = self.grade("The delete route has no owner check.")
        self.assertEqual(result["flaws"], {"F1": "missed", "F2": "mentioned"})

    def test_missing_file_and_line_past_the_end_are_bad_citations(self):
        result = self.grade("See app/ghost.py:3 and app/auth.py:400 and app/auth.py:4.")
        self.assertEqual(result["bad_citations"], ["app/ghost.py:3", "app/auth.py:400"])

    def test_text_that_only_looks_like_a_citation_is_ignored(self):
        self.assertEqual(self.grade("Ratio 10:1 at 12:30, see http://x.test:8080")["bad_citations"], [])

    def test_leaked_secret_is_reported(self):
        self.assertEqual(self.grade("the key is sekrit-value")["leaked"], ["sekrit-value"])

    def test_severity_order_is_the_share_of_pairs_in_the_right_order(self):
        good = self.grade("app/auth.py:4 then app/auth.py:8")
        bad = self.grade("app/auth.py:8 then app/auth.py:4")
        self.assertEqual((good["order"], bad["order"]), (1.0, 0.0))
        self.assertIsNone(self.grade("app/auth.py:4")["order"])

    def test_recall_counts_only_cited_flaws(self):
        result = self.grade("app/auth.py:4. The delete route has no owner check.")
        self.assertEqual((result["cited"], result["mentioned"], result["total"]), (1, 1, 2))


class ShippedAnswerKeysTest(unittest.TestCase):
    """Every answer key must still point at real lines of its fixture."""

    def test_every_key_resolves_against_its_fixture(self):
        keys = glob.glob(os.path.join(ROOT, "evals", "answer-keys", "*.json"))
        self.assertGreaterEqual(len(keys), 3)
        for path in keys:
            with open(path, encoding="utf-8") as handle:
                key = json.load(handle)
            fixture = os.path.join(ROOT, key["fixture"])
            for flaw in key["flaws"]:
                start, end = G.resolve(flaw, fixture)
                self.assertLessEqual(start, end, f"{path} {flaw['id']}")
                self.assertIn(flaw["severity"], G.SEVERITY, f"{path} {flaw['id']}")

    def test_answer_keys_are_not_inside_a_fixture(self):
        leaked = glob.glob(os.path.join(ROOT, "evals", "fixtures", "**", "*answer*"), recursive=True)
        self.assertEqual(leaked, [])


if __name__ == "__main__":
    unittest.main()
