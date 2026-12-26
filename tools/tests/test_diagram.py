import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "skills", "archwright", "scripts"))
import diagram  # noqa: E402
import lint_output  # noqa: E402

SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "diagram.py")

SPEC = """Client | browser or API client
-> 1 HTTPS create or resolve (sync)
Load balancer | TLS, request limits
-> 2 HTTP (sync)
App | stateless, 2 zones
-> 3 SQL (sync)
Database | primary + standby
"""


class DiagramTests(unittest.TestCase):
    def test_all_rows_of_a_stack_have_equal_box_width(self):
        out = diagram.render_stack(SPEC)
        box_rows = [l for l in out.split("\n") if l.startswith(("┌", "│ ", "└"))]
        self.assertTrue(box_rows)
        self.assertEqual(len({len(l) for l in box_rows}), 1)

    def test_output_passes_the_lint_checks(self):
        out = "```text\n" + diagram.render_stack(SPEC) + "\n```\n"
        self.assertEqual(lint_output.check_box_alignment(out), [])
        self.assertEqual(lint_output.check_width(out, 100), [])
        self.assertEqual(lint_output.check_fences(out), [])

    def test_arrow_labels_appear_between_boxes(self):
        out = diagram.render_stack(SPEC).split("\n")
        self.assertTrue(any("1 HTTPS create or resolve (sync)" in l for l in out))
        self.assertTrue(any(l.strip() == "▼" for l in out))

    def test_ascii_mode_uses_only_ascii(self):
        out = diagram.render_stack(SPEC, ascii_only=True)
        self.assertTrue(out.isascii())
        self.assertIn("+", out)
        self.assertIn("v", out)

    def test_single_box_has_no_arrows(self):
        out = diagram.render_stack("Only | one box")
        self.assertNotIn("▼", out)
        self.assertEqual(out.count("┌"), 1)

    def test_too_wide_content_raises(self):
        with self.assertRaises(ValueError):
            diagram.render_stack("X | " + "y" * 120, max_width=100)

    def test_empty_spec_raises(self):
        with self.assertRaises(ValueError):
            diagram.render_stack("\n\n")

    def test_label_wider_than_box_still_fits_in_width(self):
        spec = "A\n-> " + "label " * 10 + "\nB"
        out = diagram.render_stack(spec, max_width=100)
        self.assertTrue(all(len(l) <= 100 for l in out.split("\n")))

    def test_row_fans_out_and_merges_and_passes_lint(self):
        spec = ("Client | browser\n-> 1 HTTPS\nAPI | x3\n-> 2 rw\n"
                "Cache | hot || DB | primary || Queue | jobs || Search | index\n-> 3 events\nWorker\n")
        out = diagram.render_stack(spec)
        lines = out.split("\n")
        self.assertEqual(sum(line.count("▼") for line in lines), 6)  # 1 + 4 heads + 1
        self.assertEqual(lint_output.lint("```text\n" + out + "\n```\n", "standard", 100, "explain"), [])

    def test_row_boxes_share_width(self):
        out = diagram.render_stack("A | short || B | a much longer detail\n")
        tops = [seg for seg in out.split("\n")[0].split() if seg]
        self.assertEqual(len(tops), 2)
        self.assertEqual(len(tops[0]), len(tops[1]))

    def test_center_coinciding_with_row_box(self):
        out = diagram.render_stack("API\n-> x\nA || B || C\n")
        self.assertIn("┼", out)
        out2 = diagram.render_stack("API\n-> x\nA || B\n", ascii_only=True)
        self.assertTrue(all(ord(ch) < 128 for ch in out2))

    def test_no_dangling_tee_without_arrow(self):
        for spec in ("A || B\nC\n", "A\nB\n", "A\n-> x\nB || C\n"):
            out = diagram.render_stack(spec)
            self.assertNotIn("┴", out.split("\n")[-1])
            self.assertNotIn("┬", out.split("\n")[-1], spec)

    def test_arrow_between_two_rows_rejected(self):
        with self.assertRaises(ValueError):
            diagram.render_stack("A || B\n-> x\nC || D\n")

    def test_too_many_boxes_in_row_rejected(self):
        with self.assertRaises(ValueError):
            diagram.render_stack(" || ".join(f"Service {i} | detail" for i in range(8)))

    def test_cli_reads_stdin_and_exits_zero(self):
        r = subprocess.run([sys.executable, SCRIPT, "stack"], input=SPEC, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Load balancer", r.stdout)

    def test_cli_error_exits_2_without_traceback(self):
        r = subprocess.run([sys.executable, SCRIPT, "stack"], input="", capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
