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

    def test_cli_reads_stdin_and_exits_zero(self):
        r = subprocess.run([sys.executable, SCRIPT, "stack"], input=SPEC, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Load balancer", r.stdout)

    def test_cli_error_exits_2_without_traceback(self):
        r = subprocess.run([sys.executable, SCRIPT, "stack"], input="", capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
