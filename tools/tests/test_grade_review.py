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

F1 = "SQL injection at app/auth.py:4."
F2 = "Delete has no owner check, app/auth.py:8."
GAP = "\n" * 9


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

    def test_line_citation_beside_the_flaws_words_counts_as_cited(self):
        for text in ("SQL injection at app/auth.py:4", "injection: see auth.py:3-5", "auth.py line 4: injection",
                     "`app/auth.py` (lines 3-4) injection", "injection app/auth.py#L4",
                     "R1 injection\n    Evidence : app/auth.py:12, 4"):
            self.assertEqual(self.grade(text)["flaws"]["F1"], "cited", text)

    def test_a_citation_without_the_flaws_words_earns_nothing(self):
        result = self.grade("The as-is diagram reads app/auth.py:4 and app/auth.py:8.")
        self.assertEqual(result["flaws"], {"F1": "missed", "F2": "missed"})

    def test_covered_means_found_and_its_lines_cited_anywhere(self):
        apart = self.grade("See app/auth.py:4 in the diagram." + GAP + "There is SQL injection.")
        self.assertEqual((apart["cited"], apart["covered"]), (0, 1))
        never_reported = self.grade("See app/auth.py:4 in the diagram.")
        self.assertEqual(never_reported["covered"], 0)
        together = self.grade(F1)
        self.assertEqual((together["cited"], together["covered"]), (1, 1))

    def test_a_text_diagram_is_noticed(self):
        self.assertTrue(self.grade("```\n[a] --> [b]\n```")["diagram"])
        self.assertFalse(self.grade("a --> b in prose")["diagram"])
        self.assertTrue(self.grade("```text\n[a]\n  |\n  v\n[b]\n```")["diagram"])
        self.assertFalse(self.grade("```text\nname | value\nv | 2\n```")["diagram"])

    def test_absolute_links_into_the_run_folder_are_read_as_repository_paths(self):
        text = "injection, see [auth.py](/tmp/archwright-eval-S-36-ab_c1/app/auth.py:4)"
        result = self.grade(text)
        self.assertEqual((result["flaws"]["F1"], result["bad_citations"]), ("cited", []))

    def test_section_citation_counts_only_beside_the_flaw_it_describes(self):
        with open(os.path.join(self._tmp.name, "design.md"), "w", encoding="utf-8") as handle:
            handle.write("# T\n\n## 3. Ordering\n\n1. App sends price.\n2. Saved.\n3. Callback marks paid.\n\n## 4. Reading\n\nAny id.\n")
        key = {"flaws": [{"id": "D1", "severity": "critical", "file": "design.md", "from": "App sends price",
                          "to": "App sends price", "keywords": [["price"]]},
                         {"id": "D2", "severity": "high", "file": "design.md", "from": "Any id", "to": "Any id",
                          "keywords": [["another child"]]}]}
        result = G.grade(key, self._tmp.name, "The client sets the price (§3.1).\n\n\n\nSee §4 for layout.")
        self.assertEqual(result["flaws"], {"D1": "cited", "D2": "missed"})
        self.assertEqual(G.grade(key, self._tmp.name, "price is wrong (section 9)")["bad_citations"], ["§9"])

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
        good = self.grade(F1 + GAP + F2)
        bad = self.grade(F2 + GAP + F1)
        self.assertEqual((good["order"], bad["order"]), (1.0, 0.0))
        self.assertIsNone(self.grade(F1)["order"])

    def test_citations_in_the_description_of_the_system_do_not_set_the_order(self):
        as_is = "## 2. AS-IS ARCHITECTURE\n\n```text\n# not a heading\n```\n\n" + F2 + GAP
        findings = "\n\n## 3. FINDINGS\n\n" + F1 + GAP + F2
        result = self.grade(as_is + findings)
        self.assertEqual((result["order"], result["cited"]), (1.0, 2))
        self.assertIsNone(self.grade(as_is + "\n\n## 3. FINDINGS\n\n" + F1)["order"])

    def test_recall_counts_only_cited_flaws(self):
        result = self.grade(F1 + GAP + "The delete route has no owner check.")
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
