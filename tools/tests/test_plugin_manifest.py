"""The plugin manifests must stay in step with the skill they ship."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


class PluginManifestTest(unittest.TestCase):
    def setUp(self):
        self.plugin = json.loads(read(".claude-plugin", "plugin.json"))
        self.market = json.loads(read(".claude-plugin", "marketplace.json"))

    def test_plugin_version_matches_skill_version(self):
        skill = re.search(r'^  version: "(.+)"$', read("skills", "archwright", "SKILL.md"), re.M)
        self.assertEqual(self.plugin["version"], skill.group(1))

    def test_marketplace_entry_points_at_this_plugin(self):
        entry, = self.market["plugins"]
        self.assertEqual(entry["name"], self.plugin["name"])
        self.assertEqual(entry["source"], "./")
        self.assertNotIn("version", entry)  # plugin.json is the single source

    def test_skill_is_where_the_default_scan_looks(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "skills", self.plugin["name"], "SKILL.md")))

    def test_manifests_publish_no_email_address(self):
        self.assertNotIn("@", json.dumps([self.plugin.get("author"), self.market.get("owner")]))


if __name__ == "__main__":
    unittest.main()
