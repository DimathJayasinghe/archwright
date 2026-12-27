import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "evals"))
import map_kill_test as mk  # noqa: E402


class MapKillTestBuild(unittest.TestCase):
    def test_changes_apply_from_the_bottom_so_numbers_stay_valid(self):
        lines = ["a", "b", "c", "d"]
        changes = [(1, 1, ["A1", "A2"]), (3, 3, []), (4, 3, ["new"])]
        self.assertEqual(mk.apply_changes(lines, changes), ["A1", "A2", "b", "new", "d"])
        self.assertEqual(lines, ["a", "b", "c", "d"])

    def test_note_goes_under_the_title_and_the_source_is_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            source, copy = os.path.join(folder, "source"), os.path.join(folder, "copy")
            mk.write(os.path.join(source, mk.MAP), "# Title\n\nBody\n")
            mk.add_note(source, copy)
            self.assertEqual(mk.read(os.path.join(copy, mk.MAP)), f"# Title\n\n{mk.NOTE}\n\nBody\n")
            self.assertEqual(mk.read(os.path.join(source, mk.MAP)), "# Title\n\nBody\n")

    def test_only_the_listed_rows_are_marked_and_a_missing_row_stops_the_build(self):
        table = "| a | `x.py:1` |\n| b | `x.py:2` |"
        self.assertEqual(mk.mark_rows(table, ["x.py:2"]),
                         "| a | `x.py:1` |\n| b | `x.py:2` **STALE: cited code changed** |")
        with self.assertRaises(SystemExit):
            mk.mark_rows(table, ["y.py:9"])

    def test_a_source_that_differs_from_the_pinned_commit_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            for path in mk.PINNED:
                mk.write(os.path.join(folder, path), "different\n")
            with self.assertRaises(SystemExit):
                mk.check_source(folder)


if __name__ == "__main__":
    unittest.main()
