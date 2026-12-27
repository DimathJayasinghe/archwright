"""Tests for tools/measure_loading.py, the check that an agent opens the skill on rushed requests."""

from __future__ import annotations

import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import measure_loading as M  # noqa: E402


def claude(name, **inputs):
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inputs}]}})


def codex(command, kind="command_execution"):
    return json.dumps({"type": "item.started", "item": {"type": kind, "command": command, "text": command}})


class OpenedSkillTest(unittest.TestCase):
    def test_claude_skill_call_or_file_read_counts(self):
        self.assertTrue(M.opened_skill("claude", claude("Skill", skill="archwright")))
        self.assertTrue(M.opened_skill("claude", claude("Read", file_path="/w/.claude/skills/archwright/SKILL.md")))
        self.assertTrue(M.opened_skill("claude", claude("Bash", command="cat .claude/skills/archwright/SKILL.md")))

    def test_claude_other_tools_do_not_count(self):
        self.assertFalse(M.opened_skill("claude", claude("Skill", skill="something-else")))
        self.assertFalse(M.opened_skill("claude", claude("Bash", command="ls .claude/skills")))

    def test_codex_counts_only_a_command_that_opens_the_skill(self):
        self.assertTrue(M.opened_skill("codex", codex("cat .agents/skills/archwright/SKILL.md")))
        self.assertFalse(M.opened_skill("codex", codex("rg --files")))
        self.assertFalse(M.opened_skill("codex", codex("I used archwright/SKILL.md", kind="agent_message")))

    def test_noise_lines_do_not_count(self):
        for line in ("", "not json", "[]", '{"type": "turn.started"}', '{"message": {"content": "text"}}',
                     '{"type": "error", "message": "rate limited"}', '{"item": "text"}'):
            self.assertFalse(M.opened_skill("claude", line), line)
            self.assertFalse(M.opened_skill("codex", line), line)


class PromptSetTest(unittest.TestCase):
    def test_ten_prompts_with_real_fixtures_that_never_name_the_skill(self):
        for name in ("loading-prompts.json", "loading-prompts-holdout.json"):
            cases = M.load_cases(os.path.join(ROOT, "evals", name))
            self.assertEqual(len(cases), 10, name)
            for case in cases:
                self.assertNotIn("archwright", case["prompt"].lower())
                if case["fixture"]:
                    self.assertTrue(os.path.isdir(os.path.join(ROOT, case["fixture"])), case["fixture"])

    def test_the_holdout_repeats_no_prompt(self):
        first = {c["prompt"] for c in M.load_cases()}
        holdout = M.load_cases(os.path.join(ROOT, "evals", "loading-prompts-holdout.json"))
        self.assertEqual(first & {c["prompt"] for c in holdout}, set())


if __name__ == "__main__":
    unittest.main()
