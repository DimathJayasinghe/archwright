import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import lint_results  # noqa: E402
import run_eval  # noqa: E402


class CleanOpencodeOutputTests(unittest.TestCase):
    def test_strips_banner_and_escapes(self):
        raw = "\x1b[0m\n> build · some-model\nHello\n\nWorld\n"
        model, answer = run_eval.clean_opencode_output(raw)
        self.assertEqual(model, "some-model")
        self.assertEqual(answer, "Hello\n\nWorld")

    def test_no_banner_keeps_text(self):
        model, answer = run_eval.clean_opencode_output("Just text\n")
        self.assertEqual(model, "unknown")
        self.assertEqual(answer, "Just text")

    def test_empty_input(self):
        self.assertEqual(run_eval.clean_opencode_output(""), ("unknown", ""))

    def test_model_read_from_stderr_banner(self):
        model, answer = run_eval.opencode_answer("ok\n", "\x1b[0m\n> build \u00b7 free-model\n")
        self.assertEqual((model, answer), ("free-model", "ok"))

    def test_unknown_agent_rejected(self):
        with self.assertRaises(ValueError):
            run_eval.build_command("nope", "p", "/tmp", "/tmp/x")

    def test_opencode_command_has_prompt_last(self):
        cmd = run_eval.build_command("opencode", "hello", "/tmp", "/tmp/x")
        self.assertEqual(cmd[0], "opencode")
        self.assertEqual(cmd[-1], "hello")


class SkillVersionTests(unittest.TestCase):
    def test_version_is_short_sha_or_unknown(self):
        version = run_eval.skill_version()
        self.assertRegex(version, r"^([0-9a-f]{7,}(\+dirty)?|unknown)$")


class ScenarioIdTests(unittest.TestCase):
    def test_ids_for_each_agent(self):
        for name in ("S-09-opencode-run1.md", "S-09-codex-run2.md", "S-09-gemini-run1.md"):
            self.assertEqual(lint_results.scenario_id(name), "S-09")


if __name__ == "__main__":
    unittest.main()
