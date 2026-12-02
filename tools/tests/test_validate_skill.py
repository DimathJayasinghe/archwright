import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(ROOT, "tools", "validate_skill.py")
sys.path.insert(0, os.path.dirname(TOOL))

import validate_skill as V  # noqa: E402

GOOD_FM = "---\nname: demo\ndescription: Does a thing. Use when asked about the thing.\nlicense: MIT\n---\n"


def make_skill(root, name="demo", skill_md=None, refs=None, others=None):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    if skill_md is not None:
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write(skill_md)
    for rel, content in {**(refs or {}), **(others or {})}.items():
        path = os.path.join(d, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
    return d


class ValidateSkillTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def codes(self, d):
        return [v.split(":", 1)[0] for v in V.validate(d)]

    def test_valid_minimal_skill_passes(self):
        d = make_skill(self.root, skill_md=GOOD_FM + "# Demo\n")
        self.assertEqual(V.validate(d), [])

    def test_valid_skill_with_folded_description_and_metadata(self):
        fm = "---\nname: demo\ndescription: >-\n  First line\n  second line.\nmetadata:\n  version: \"0.1\"\n---\n"
        self.assertEqual(V.validate(make_skill(self.root, skill_md=fm + "body\n")), [])

    def test_missing_skill_md(self):
        d = make_skill(self.root)
        self.assertEqual(self.codes(d), ["NO_SKILL_MD"])

    def test_missing_frontmatter(self):
        d = make_skill(self.root, skill_md="# no frontmatter\n")
        self.assertEqual(self.codes(d), ["FRONTMATTER"])

    def test_uppercase_name(self):
        d = make_skill(self.root, name="Demo", skill_md=GOOD_FM.replace("name: demo", "name: Demo"))
        self.assertEqual(self.codes(d), ["NAME_FORMAT"])

    def test_double_hyphen_name(self):
        d = make_skill(self.root, name="de--mo", skill_md=GOOD_FM.replace("name: demo", "name: de--mo"))
        self.assertEqual(self.codes(d), ["NAME_FORMAT"])

    def test_name_must_match_directory(self):
        d = make_skill(self.root, name="other", skill_md=GOOD_FM)
        self.assertEqual(self.codes(d), ["NAME_DIR"])

    def test_description_too_long(self):
        fm = GOOD_FM.replace("Does a thing. Use when asked about the thing.", "x" * 1025)
        self.assertEqual(self.codes(make_skill(self.root, skill_md=fm)), ["DESC_LENGTH"])

    def test_description_missing(self):
        fm = "---\nname: demo\n---\n"
        self.assertEqual(self.codes(make_skill(self.root, skill_md=fm)), ["DESC_MISSING"])

    def test_unknown_key(self):
        fm = GOOD_FM.replace("license: MIT\n", "license: MIT\ncolor: red\n")
        self.assertEqual(self.codes(make_skill(self.root, skill_md=fm)), ["UNKNOWN_KEY"])

    def test_line_limit(self):
        ok = GOOD_FM + "line\n" * 400
        too_long = GOOD_FM + "line\n" * 600
        self.assertEqual(V.validate(make_skill(self.root, name="demo", skill_md=ok)), [])
        self.assertEqual(self.codes(make_skill(self.root, name="demo", skill_md=too_long)), ["BODY_LINES"])

    def test_missing_referenced_file(self):
        body = GOOD_FM + "See `references/missing.md` and run `python3 scripts/tool.py`.\n"
        d = make_skill(self.root, skill_md=body, others={"scripts/tool.py": "print('x')\n"})
        self.assertEqual(self.codes(d), ["MISSING_FILE"])

    def test_reference_file_needs_when_to_read_header(self):
        d = make_skill(self.root, skill_md=GOOD_FM + "See references/a.md\n",
                       refs={"references/a.md": "# A\n\nNo header line here.\n"})
        self.assertEqual(self.codes(d), ["REF_HEADER"])
        d2 = make_skill(self.root, name="demo", skill_md=GOOD_FM + "See references/a.md\n",
                        refs={"references/a.md": "# A\n\nWhen to read this: for tests.\n"})
        self.assertEqual(V.validate(d2), [])

    def test_repo_only_reference_flagged(self):
        d = make_skill(self.root, skill_md=GOOD_FM + "Links are in `docs/sources.md`.\n")
        self.assertEqual(self.codes(d), ["REPO_ONLY_REF"])

    def test_vendor_name_flagged_in_reference(self):
        d = make_skill(self.root, skill_md=GOOD_FM + "body\n",
                       refs={"references/a.md": "When to read this: x.\n\nRun it in Codex.\n"})
        self.assertEqual(self.codes(d), ["VENDOR_NAME"])

    def test_cloud_vendor_names_allowed(self):
        d = make_skill(self.root, skill_md=GOOD_FM + "AWS, Azure, and Google Cloud are fine.\n"
                       "Cursor pagination is a technique, not a product.\n")
        self.assertEqual(V.validate(d), [])

    def test_reference_nesting_limited_to_designs(self):
        hdr = "# X\n\nWhen to read this: always.\n"
        d = make_skill(self.root, skill_md=GOOD_FM,
                       refs={"references/designs/ok.md": hdr, "references/deep/nested/bad.md": hdr})
        self.assertEqual(self.codes(d), ["REF_NESTING"])

    def test_cli_exit_codes(self):
        good = make_skill(self.root, name="demo", skill_md=GOOD_FM)
        bad = make_skill(self.root, name="bad", skill_md="nothing\n")
        ok = subprocess.run([sys.executable, TOOL, good], capture_output=True, text=True)
        no = subprocess.run([sys.executable, TOOL, bad], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(no.returncode, 1)
        self.assertIn("FRONTMATTER", no.stdout)


if __name__ == "__main__":
    unittest.main()
