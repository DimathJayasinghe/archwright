"""The checker's rules for reviews of an existing system."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "archwright", "scripts"))
import lint_output as L  # noqa: E402

GOOD = """Review of repair-desk. Two serious problems.

## 1. INSPECTED
app/ and schema.sql. Nothing was run.

## 2. AS-IS ARCHITECTURE
```text
┌────────┐  HTTP, sync   ┌─────────┐
│ Tenant │──────────────▶│ API R1  │
└────────┘               └─────────┘
```

## 3. FINDINGS
```text
R1  [Critical]  Any user can read any company's order
    Evidence : app/a.py:2-3
    Happens  : a logged-in user changes the id and reads another company's data
    Fix      : filter by company

R2  [Medium]  Escalation runs in every process
    Evidence : inferred: the thread starts in create_app and four workers call it
    Happens  : contractors get the same mail several times
    Fix      : run it in one scheduled job
```

## 4. KEEP
Parameterised queries.

## 5. FIX PLAN
1. R1, then R2.

## 6. VERIFY
Whether the database is reachable from the internet.
"""


def codes(text, **kwargs):
    return sorted({f.code for f in L.lint(text, "standard", 100, "review", **kwargs)})


class ReviewRulesTest(unittest.TestCase):
    def test_complete_review_is_clean(self):
        self.assertEqual(codes(GOOD), [])

    def test_missing_section_is_reported(self):
        self.assertIn("MISSING_SECTION", codes(GOOD.replace("## 4. KEEP\n", "")))

    def test_review_without_finding_blocks_is_reported(self):
        start, end = GOOD.index("R1  [Critical]"), GOOD.index("## 4. KEEP")
        self.assertIn("NO_FINDINGS", codes(GOOD[:start] + "```\n\n" + GOOD[end:]))

    def test_each_finding_needs_all_three_fields(self):
        self.assertIn("FINDING_FIELD", codes(GOOD.replace("    Fix      : filter by company\n", "")))

    def test_unknown_severity_is_reported(self):
        self.assertIn("FINDING_SEVERITY", codes(GOOD.replace("[Medium]", "[Severe]")))

    def test_findings_must_be_ordered_by_severity(self):
        text = GOOD.replace("[Critical]", "[Low]")
        self.assertIn("FINDING_ORDER", codes(text))

    def test_repeated_id_is_reported(self):
        self.assertIn("FINDING_ID", codes(GOOD.replace("R2  [Medium]", "R1  [Medium]")))

    def test_evidence_must_point_somewhere(self):
        self.assertIn("FINDING_EVIDENCE", codes(GOOD.replace("app/a.py:2-3", "the orders module")))
        self.assertEqual(codes(GOOD.replace("app/a.py:2-3", "design.md section 5")), [])

    def test_as_is_diagram_is_required(self):
        start, end = GOOD.index("```text"), GOOD.index("## 3. FINDINGS")
        self.assertIn("NO_AS_IS_DIAGRAM", codes(GOOD[:start] + GOOD[end:]))

    def test_an_ascii_diagram_with_vertical_arrows_counts(self):
        start, end = GOOD.index("```text"), GOOD.index("## 3. FINDINGS")
        ascii_diagram = "```text\nClient\n  |\n  | HTTP\n  v\nAPI (R1)\n```\n\n"
        self.assertNotIn("NO_AS_IS_DIAGRAM", codes(GOOD[:start] + ascii_diagram + GOOD[end:]))
        table = "```text\nname | value\nv | 2\n```\n\n"
        self.assertIn("NO_AS_IS_DIAGRAM", codes(GOOD[:start] + table + GOOD[end:]))

    def test_other_modes_ignore_review_rules(self):
        self.assertEqual(L.lint("hello", "standard", 100, "explain"), [])


class ShippedExampleTest(unittest.TestCase):
    def test_the_example_in_review_mode_passes_its_own_checker(self):
        path = os.path.join(ROOT, "skills", "archwright", "references", "review-mode.md")
        with open(path, encoding="utf-8") as handle:
            example = handle.read().split("````markdown\n")[1].split("\n````")[0]
        self.assertEqual(L.lint(example, "standard", 100, "review"), [])


class CitationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self._tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, "app"))
        with open(os.path.join(self.repo, "app", "a.py"), "w", encoding="utf-8") as handle:
            handle.write("one\nSECRET-LINE\nthree\n")
        with open(os.path.join(self._tmp.name, "outside.py"), "w", encoding="utf-8") as handle:
            handle.write("x\n" * 9)

    def tearDown(self):
        self._tmp.cleanup()

    def findings(self, evidence):
        return L.lint(GOOD.replace("app/a.py:2-3", evidence), "standard", 100, "review", repo=self.repo)

    def test_existing_lines_pass(self):
        for evidence in ("app/a.py:2-3", "app/a.py:1,3", "a.py:2"):
            self.assertEqual(self.findings(evidence), [], evidence)

    def test_absolute_path_inside_the_repository_passes(self):
        self.assertEqual(self.findings(os.path.join(os.path.realpath(self.repo), "app", "a.py") + ":2"), [])

    def test_windows_style_paths_are_valid_evidence(self):
        self.assertEqual(self.findings("app\\a.py:2"), [])
        self.assertEqual(L._citations("C:\\work\\repo\\app\\a.py:2"), [("C:/work/repo/app/a.py", "2")])
        self.assertEqual(L._citations("see C:/repo/app/a.py:2, 3"), [("C:/repo/app/a.py", "2, 3")])

    def test_dotfiles_makefiles_and_bracketed_folders_are_valid_evidence(self):
        os.makedirs(os.path.join(self.repo, "src", "[id]"))
        for name in (".env", "Makefile", os.path.join("src", "[id]", "route.ts")):
            with open(os.path.join(self.repo, name), "w", encoding="utf-8") as handle:
                handle.write("a\nb\nc\nd\n")
        for evidence in (".env:3", "Makefile:4", "src/[id]/route.ts:2"):
            self.assertEqual(self.findings(evidence), [], evidence)

    def test_urls_and_clock_times_are_not_citations(self):
        self.assertEqual(self.findings("app/a.py:2 (see http://host.example:8080/x)"), [])
        self.assertEqual([f.code for f in self.findings("it fails at 12:30")], ["FINDING_EVIDENCE"])

    def test_invented_file_or_line_is_reported(self):
        for evidence in ("app/ghost.py:1", "app/a.py:40", "app/a.py:3-2"):
            self.assertEqual([f.code for f in self.findings(evidence)], ["BAD_CITATION"], evidence)

    def test_paths_outside_the_repository_are_rejected(self):
        for evidence in ("../outside.py:1", os.path.join(self._tmp.name, "outside.py") + ":1"):
            self.assertIn("BAD_CITATION", [f.code for f in self.findings(evidence)], evidence)

    def test_file_contents_are_never_printed(self):
        messages = " ".join(f.message for f in self.findings("app/a.py:40"))
        self.assertNotIn("SECRET-LINE", messages)


if __name__ == "__main__":
    unittest.main()
