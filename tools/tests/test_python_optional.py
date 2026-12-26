"""The skill must stay usable on a machine that has no Python."""

from __future__ import annotations

import glob
import os
import re
import unittest

SKILL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "skills", "archwright")


def markdown_files() -> dict[str, str]:
    files = {}
    for path in glob.glob(os.path.join(SKILL, "**", "*.md"), recursive=True):
        with open(path, encoding="utf-8") as handle:
            files[os.path.relpath(path, SKILL)] = handle.read()
    return files


class PythonOptionalTest(unittest.TestCase):
    def test_every_file_with_a_script_command_says_what_to_do_without_python(self):
        missing = [name for name, text in markdown_files().items()
                   if "python3 scripts/" in text and not re.search(r"without\s+python", text, re.IGNORECASE)]
        self.assertEqual(sorted(missing), [])

    def test_nothing_is_gated_on_a_shell_alone(self):
        # A shell does not imply Python.
        gate = re.compile(r"shell\s+is\s+available|without\s+a\s+shell|no\s+shell|shell\s+is\s+present", re.IGNORECASE)
        self.assertEqual(sorted(name for name, text in markdown_files().items() if gate.search(text)), [])

    def test_the_main_file_names_other_interpreters_and_forbids_installing(self):
        text = " ".join(markdown_files()["SKILL.md"].split())
        for phrase in ("`python`", "`py -3`", "Do not install Python"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
