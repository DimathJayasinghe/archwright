import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "lint_output.py")
EXAMPLE = os.path.join(ROOT, "skills", "archwright", "assets", "worked-example.md")
sys.path.insert(0, os.path.dirname(SCRIPT))

import lint_output as L  # noqa: E402


def fence(lines):
    return "```text\n" + "\n".join(lines) + "\n```\n"


GOOD_DECISION = """\
D1  Code generation
    Context   : need unique codes (F1)
    Options   : (a) hash and truncate  (b) counter then base62
    Chosen    : (b)
    Because   : A1 says 6B rows, so collisions matter
    Gave up   : a counter dependency
    Revisit if: writes exceed 10x current load
"""

REQ = "  F1  func   create a link   p95 < 300 ms\n  N1  avail  redirects work   99.95%\n"


class LintOutputTests(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(EXAMPLE), "worked example not written yet")
    def test_clean_example_passes(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            self.assertEqual(L.lint(fh.read()), [])

    def test_empty_input_reports_missing_sections(self):
        findings = L.lint("")
        self.assertEqual({f.code for f in findings}, {"MISSING_SECTION", "NO_SPOF_PASS", "NO_DATA_PROTECTION"})
        self.assertEqual(len(findings), 14)

    def test_whitespace_only_input_does_not_crash(self):
        self.assertTrue(L.lint("   \n\n\t\n"))

    def test_bold_numbered_headings_count_as_sections(self):
        text = "\n".join([
            "**1. Requirements and assumptions**",
            "**2. NAPKIN MATH**",
            "__3. Architecture__",
            "**6. Decisions.**",
            "**7. Failure modes**",
            "**8. Security and abuse**",
            "**9. Deployment and cloud mapping**",
        ])
        self.assertEqual(L.check_sections(text, "quick"), [])

    def test_ids_defined_as_bullets_or_table_rows_count(self):
        text = "\n".join([
            "- **F1:** Upload photos.",
            "* N1: p95 under 300 ms.",
            "| F2 | Follow users |",
            "- **F3** - Report abuse.",
            "See F1, F2, F3 and N1.",
        ])
        self.assertEqual(L.check_references(text), [])

    def test_inline_definition_with_colon_counts(self):
        text = "Provisional target **N1:** keep p95 under 300 ms.\nWe track N1 weekly."
        self.assertEqual(L.check_references(text), [])

    def test_still_flags_truly_undefined_ids(self):
        refs = L.check_references("- **F1:** Upload.\nCovers F1 and F9.")
        self.assertEqual([f.message for f in refs], ["reference to undefined F9"])

    def test_quick_depth_needs_seven_sections(self):
        text = ("1. REQUIREMENTS\n2. NAPKIN MATH\n3. ARCHITECTURE\n6. DECISIONS\n7. FAILURE MODES\n"
                "8. SECURITY AND ABUSE\n9. DEPLOYMENT\n")
        self.assertEqual(L.check_sections(text, "quick"), [])
        self.assertEqual(len(L.check_sections(text, "standard")), 5)

    def test_quick_depth_reports_missing_security(self):
        text = "1. REQUIREMENTS\n2. NAPKIN MATH\n3. ARCHITECTURE\n6. DECISIONS\n7. FAILURE MODES\n9. DEPLOYMENT\n"
        messages = [f.message for f in L.check_sections(text, "quick")]
        self.assertEqual(len(messages), 1)
        self.assertTrue(messages[0].startswith("missing section: SECURITY"))
        self.assertIn("## 8. SECURITY AND ABUSE", messages[0])

    def test_non_greenfield_modes_do_not_demand_twelve_sections(self):
        for mode in ("explain", "cost", "decide", "scaleup"):
            self.assertEqual(L.check_sections("just prose\n", "standard", mode=mode), [], mode)

    def test_scaleup_mode_does_not_require_headings(self):
        self.assertEqual(L.check_sections("prose with numbers\n", "standard", mode="scaleup"), [])

    def test_cloud_mode_needs_three_sections(self):
        text = "## 3. ARCHITECTURE\n## 9. DEPLOYMENT AND CLOUD MAPPING\n## 10. OPERATIONS\n"
        self.assertEqual(L.check_sections(text, "standard", mode="cloud"), [])

    def test_decide_mode_requires_a_decision_block(self):
        self.assertEqual([f.code for f in L.lint("prose only\n", mode="decide")], ["NO_DECISION_BLOCK"])
        block = ("D1  Keep the monolith\n    Context   : 8 developers (A1)\n"
                 "    Options   : (a) monolith  (b) services\n    Chosen    : (a)\n"
                 "    Because   : A1 has 8 developers, no split need\n    Gave up   : independent deploys\n"
                 "    Revisit if: deploy waits exceed 2 days a week -> extract one module\n")
        self.assertEqual(L.lint(block, mode="decide"), [])

    def test_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            L.check_sections("x", "standard", mode="nope")

    def test_section_heading_variants_are_accepted(self):
        for heading in ("5. FLOW: redirect", "## 5. REQUEST FLOWS", "5. Request flow", "### Flow"):
            text = heading + "\n"
            missing = [f.message for f in L.check_sections(text, "standard") if "FLOW" in f.message]
            self.assertEqual(missing, [], heading)
        self.assertEqual([f.message for f in L.check_sections("6. DECISION\n", "quick") if "DECISIONS" in f.message], [])

    def test_width_flags_101_char_code_line(self):
        long_line, ok_line = "x" * 101, "x" * 100
        text = "intro\n```text\n%s\n%s\n```\n%s\n" % (ok_line, long_line, long_line)
        found = L.check_width(text, 100)
        self.assertEqual([(f.code, f.line) for f in found], [("WIDTH", 4)])

    def test_crlf_and_tabs_do_not_crash(self):
        text = "```text\r\n\tabc\r\n```\r\n"
        self.assertIsInstance(L.lint(text), list)
        self.assertEqual(L.check_width(text, 100), [])

    def test_unclosed_fence(self):
        found = L.check_fences("```text\nabc\n")
        self.assertEqual([f.code for f in found], ["UNCLOSED_FENCE"])
        self.assertEqual(L.check_fences("```text\nabc\n```\n"), [])

    def test_box_misaligned_right_border(self):
        bad = ["┌────┐", "│ ab│", "└────┘"]
        good = ["┌────┐", "│ ab │", "└────┘"]
        self.assertEqual([f.code for f in L.check_box_alignment(fence(bad))], ["BOX_MISALIGNED"])
        self.assertEqual(L.check_box_alignment(fence(good)), [])

    def test_box_with_arrow_between_boxes_ok(self):
        rows = ["┌───┐   ┌───┐", "│ a │──▶│ b │", "└───┘   └───┘"]
        self.assertEqual(L.check_box_alignment(fence(rows)), [])

    def test_unclosed_box_reported(self):
        rows = ["┌────┐", "│ ab │"]
        self.assertEqual([f.code for f in L.check_box_alignment(fence(rows))], ["BOX_MISALIGNED"])

    def test_decision_block_complete_passes(self):
        self.assertEqual(L.check_decisions(GOOD_DECISION), [])

    def test_decision_requires_all_fields(self):
        text = GOOD_DECISION.replace("    Gave up   : a counter dependency\n", "")
        found = L.check_decisions(text)
        self.assertEqual([f.code for f in found], ["DECISION_FIELD"])
        self.assertIn("Gave up", found[0].message)

    def test_decision_needs_two_options(self):
        text = GOOD_DECISION.replace("(a) hash and truncate  (b) counter then base62", "(a) only one")
        self.assertEqual([f.code for f in L.check_decisions(text)], ["DECISION_OPTIONS"])

    def test_decision_options_may_continue_on_next_line(self):
        text = GOOD_DECISION.replace(
            "(a) hash and truncate  (b) counter then base62",
            "(a) hash and truncate\n                (b) counter then base62",
        )
        self.assertEqual(L.check_decisions(text), [])

    def test_decision_because_needs_evidence(self):
        bad = GOOD_DECISION.replace("A1 says 6B rows, so collisions matter", "best practice")
        self.assertEqual([f.code for f in L.check_decisions(bad)], ["DECISION_BECAUSE"])

    def test_decision_revisit_must_be_observable(self):
        bad = GOOD_DECISION.replace("writes exceed 10x current load", "if needed")
        self.assertEqual([f.code for f in L.check_decisions(bad)], ["DECISION_REVISIT"])

    def test_undefined_reference(self):
        text = REQ + "D1  Choice\n    Because   : N9 demands it\n"
        found = L.check_references(text)
        self.assertEqual([f.code for f in found], ["UNDEFINED_REF"])
        self.assertIn("N9", found[0].message)
        self.assertEqual(L.check_references(REQ + "see N1 and F1\n"), [])

    def test_emoji_flagged_arrows_allowed(self):
        self.assertEqual([f.code for f in L.check_emoji("ship it \U0001F680")], ["EMOJI"])
        self.assertEqual(L.check_emoji("▶ ▼ ◀ ─ │ ┌ ┐ └ ┘ ╌ →"), [])

    def test_cli_exit_codes(self):
        empty = subprocess.run([sys.executable, SCRIPT, "-"], input="", capture_output=True, encoding="utf-8")
        self.assertEqual(empty.returncode, 1)
        self.assertIn("LINT MISSING_SECTION", empty.stdout)
        if os.path.exists(EXAMPLE):
            ok = subprocess.run([sys.executable, SCRIPT, EXAMPLE], capture_output=True, encoding="utf-8")
            self.assertEqual((ok.returncode, ok.stdout), (0, ""))



class DashDefinitionTests(unittest.TestCase):
    def test_bold_id_with_em_dash_is_a_definition(self):
        text = "- **F1 \u2014 Grounded answers:** cite sources.\n\nThe design meets F1.\n"
        self.assertEqual([f for f in L.check_references(text) if f.code == "UNDEFINED_REF"], [])

class SpofTests(unittest.TestCase):
    def test_standard_without_spof_flagged(self):
        codes = [f.code for f in L.check_spof("## 7. FAILURE MODES\nnone", "standard", "greenfield")]
        self.assertEqual(codes, ["NO_SPOF_PASS"])

    def test_spof_table_passes(self):
        self.assertEqual(L.check_spof("Component  SPOF?  Fix", "standard", "greenfield"), [])
        self.assertEqual(L.check_spof("no single point of failure", "deep", "production"), [])
        self.assertEqual(L.check_spof("| Component | Redundancy or failure behavior |", "standard", "greenfield"), [])
        self.assertEqual(L.check_spof("Component       Copies     Zones", "standard", "greenfield"), [])

    def test_quick_and_decide_exempt(self):
        self.assertEqual(L.check_spof("x", "quick", "greenfield"), [])
        self.assertEqual(L.check_spof("x", "standard", "decide"), [])

    def test_mere_or_negated_spof_mentions_do_not_pass(self):
        for text in ("we should consider SPOF.", "SPOF table missing.",
                     "There is no SPOF analysis.", "SPOF is not documented."):
            self.assertEqual([f.code for f in L.check_spof(text, "standard", "greenfield")],
                             ["NO_SPOF_PASS"], text)


class DataProtectionTests(unittest.TestCase):
    def test_missing_rpo_flagged(self):
        codes = [f.code for f in L.check_data_protection("no targets", "standard", "greenfield")]
        self.assertEqual(codes, ["NO_DATA_PROTECTION"])

    def test_rpo_passes_and_quick_exempt(self):
        self.assertEqual(L.check_data_protection("RPO 5 min", "standard", "production"), [])
        self.assertEqual(L.check_data_protection("x", "quick", "greenfield"), [])

    def test_negated_or_targetless_rpo_mentions_do_not_pass(self):
        for text in ("RPO is not defined.", "we have no RPO.", "RPO: TBD.", "We should discuss RPO."):
            self.assertEqual([f.code for f in L.check_data_protection(text, "standard", "production")],
                             ["NO_DATA_PROTECTION"], text)
        self.assertEqual(L.check_data_protection("No data loss; RPO 5 min.", "standard", "production"), [])
        self.assertEqual(L.check_data_protection("| Data | RPO | RTO |\n| Orders | 5 min | 1 h |",
                                                 "standard", "production"), [])


class RateMathTests(unittest.TestCase):
    def test_correct_daily_to_per_second_rate_passes(self):
        self.assertEqual(L.check_rate_math("100,000 / 86,400 = 1.16 orders/s\n"), [])
        self.assertEqual(L.check_rate_math("1 / 8 = 12.5%\n"), [])

    def test_invented_rate_is_flagged(self):
        text = "100,000 / 86,400 = 12 orders/s\n"
        found = L.check_rate_math(text)
        self.assertEqual([f.code for f in found], ["RATE_MATH"])

    def test_wrong_percent_is_flagged(self):
        self.assertEqual([f.code for f in L.check_rate_math("1 / 8 = 50%\n")], ["RATE_MATH"])

    def test_product_chains_are_not_misread_as_plain_division(self):
        text = "Browse avg 1,000,000 x 20 / 86,400 = 231 reads/s\n"
        self.assertEqual(L.check_rate_math(text), [])

    def test_zero_denominator_flagged(self):
        self.assertEqual([f.code for f in L.check_rate_math("1 / 0 = 0\n")], ["RATE_MATH"])

    def test_small_wrong_rates_are_flagged(self):
        for line in ("1 / 1000 = 0.05 req/s\n", "1 / 1000000 = 0.04 x\n"):
            self.assertEqual([f.code for f in L.check_rate_math(line)], ["RATE_MATH"], line)
        self.assertEqual(L.check_rate_math("1 / 1000 = 0.001 req/s\n"), [])

    def test_rounded_displayed_rate_is_accepted(self):
        # Historical S-21 line: 100 / 3,600 is 0.0277..., legitimately printed as 0.03.
        self.assertEqual(L.check_rate_math("100 / 3,600 = 0.03 per second\n"), [])
        self.assertEqual(L.check_rate_math("100000 / 86400 = 1.2 orders/s\n"), [])

    def test_compound_expressions_are_not_false_positives(self):
        self.assertEqual(L.check_rate_math("10 + 100 / 2 = 60 req/s\n"), [])
        self.assertEqual(L.check_rate_math("10 - 100 / 2 = -40 req/s\n"), [])

    def test_negative_division_is_checked(self):
        self.assertEqual(L.check_rate_math("-100 / 20 = -5 req/s\n"), [])
        self.assertEqual([f.code for f in L.check_rate_math("-100 / 20 = 5 req/s\n")],
                         ["RATE_MATH"])


class SectionHeadingTests(unittest.TestCase):
    def test_body_prose_does_not_satisfy_section_headings(self):
        text = ("Our failure modes and security and deployment are described here. "
                "Recovery, backups, and operations are discussed too.\n")
        codes = [f.code for f in L.check_sections(text, "quick")]
        self.assertEqual(codes, ["MISSING_SECTION"] * len(L.QUICK_SECTIONS))

    def test_numbered_and_bold_headings_still_pass(self):
        text = "1. REQUIREMENTS\n2. NAPKIN MATH\n3. ARCHITECTURE\n6. DECISIONS\n**7. FAILURE MODES**\n## 8. SECURITY\n9. DEPLOYMENT\n"
        self.assertEqual(L.check_sections(text, "quick"), [])

    def test_sections_in_wrong_order_are_flagged(self):
        text = ("1. REQUIREMENTS\n2. ARCHITECTURE\n3. NAPKIN MATH\n6. DECISIONS\n"
                "7. FAILURE MODES\n8. SECURITY\n9. DEPLOYMENT\n")
        found = L.check_sections(text, "quick")
        self.assertEqual([f.code for f in found], ["SECTION_ORDER"])
        self.assertEqual(found[0].line, 2)
        self.assertIn("ARCHITECTURE", found[0].message)
        self.assertIn("NAPKIN", found[0].message)


if __name__ == "__main__":
    unittest.main()
