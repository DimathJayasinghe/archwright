import os
import shutil
import subprocess
import sys
import tempfile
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

    def test_empty_stdout_falls_back_to_stderr(self):
        model, answer = run_eval.opencode_answer("", "> build \u00b7 m\n## 1. REQUIREMENTS\n")
        self.assertEqual((model, answer), ("m", "## 1. REQUIREMENTS"))

    def test_unknown_agent_rejected(self):
        with self.assertRaises(ValueError):
            run_eval.build_command("nope", "p", "/tmp", "/tmp/x")

    def test_every_agent_has_a_command_and_skill_folder(self):
        for agent in run_eval.AGENTS:
            cmd = run_eval.build_command(agent, "hello", "/tmp", "/tmp/x")
            self.assertIn("hello", cmd, agent)
            self.assertTrue(run_eval.SKILL_DIRS[agent], agent)

    def test_read_only_flags(self):
        self.assertIn("--ignore-user-config", run_eval.build_command("codex", "p", "/tmp", "/x"))
        cmd = run_eval.build_command("claude", "p", "/tmp", "/x")
        self.assertIn("--setting-sources", cmd)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "project")
        self.assertEqual(cmd[-2:], ["--", "p"])  # variadic flags must not swallow the prompt
        self.assertNotIn("Bash(python3 *)", cmd)
        scripts = os.path.join("/tmp", ".claude/skills/archwright/scripts")  # OS separator
        self.assertIn(f"Bash(python3 {scripts}/*)", cmd)
        self.assertIn("ask", run_eval.build_command("cursor", "p", "/tmp", "/x"))
        self.assertIn("read-only", run_eval.build_command("codex", "p", "/tmp", "/x"))

    @unittest.skipIf(os.name == "nt", "the shims are POSIX shell scripts")
    def test_hidden_python_fails_like_a_missing_command_and_records_the_call(self):
        with tempfile.TemporaryDirectory() as folder:
            log = run_eval.hide_python(folder)
            env = dict(os.environ, PATH=folder + os.pathsep + os.environ["PATH"])
            for name in ("python3", "python", "py"):
                result = subprocess.run(["sh", "-c", f"{name} tool.py --x"], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 127, name)
                self.assertIn("not found", result.stderr)
            with open(log, encoding="utf-8") as handle:
                self.assertEqual(handle.read().splitlines(),
                                 ["python3 tool.py --x", "python tool.py --x", "py tool.py --x"])

    def test_codex_runs_get_an_empty_home_but_keep_their_sign_in_folder(self):
        env = run_eval.isolate_codex({"HOME": "/home/someone", "PATH": "/bin"}, "/tmp/empty")
        self.assertEqual(env["HOME"], "/tmp/empty")
        self.assertEqual(env["CODEX_HOME"], os.path.join("/home/someone", ".codex"))
        self.assertEqual(env["PATH"], "/bin")
        kept = run_eval.isolate_codex({"HOME": "/home/someone", "CODEX_HOME": "/elsewhere"}, "/tmp/empty")
        self.assertEqual(kept["CODEX_HOME"], "/elsewhere")

    def test_python_note_does_not_report_zero_calls_it_could_not_count(self):
        self.assertIn("calls not recorded", run_eval.python_note("codex", []))
        self.assertNotIn("0", run_eval.python_note("codex", []))
        note = run_eval.python_note("claude", ["python3 a.py", "python3 b.py", "py c.py"])
        self.assertIn("calls attempted: 3 | names: py; python3", note)
        self.assertIn("calls attempted: 0 | names: none", run_eval.python_note("claude", []))

    def test_unknown_agent_cli_exits_2(self):
        with self.assertRaises(SystemExit) as ctx:
            run_eval.main(["--variant", "skill", "--agents", "nope", "--scenarios", "S-01"])
        self.assertEqual(ctx.exception.code, 2)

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


class PrepareWorkdirTests(unittest.TestCase):
    def test_opencode_gets_web_denied_config(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            run_eval.prepare_workdir("opencode", d)
            with open(os.path.join(d, "opencode.json"), encoding="utf-8") as h:
                cfg = json.load(h)
            self.assertEqual(cfg["permission"]["websearch"], "deny")

    def test_other_agents_untouched(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            run_eval.prepare_workdir("codex", d)
            self.assertEqual(os.listdir(d), [])


class WritingScenarioTest(unittest.TestCase):
    """Scenarios marked `Writes: yes` may change the throwaway copy of the fixture."""

    def test_only_a_writing_scenario_gets_a_writable_codex_sandbox(self):
        read_only = run_eval.build_command("codex", "p", "/w", "/w/last")
        writable = run_eval.build_command("codex", "p", "/w", "/w/last", writes=True)
        self.assertEqual(read_only[read_only.index("--sandbox") + 1], "read-only")
        self.assertEqual(writable[writable.index("--sandbox") + 1], "workspace-write")

    def test_the_flag_is_read_from_the_scenario_file(self):
        self.assertTrue(run_eval.writes_flag("# S\n\nWrites: yes\n"))
        self.assertFalse(run_eval.writes_flag("# S\n\nDepth: quick\n"))

    def test_changed_files_reports_new_and_edited_files_but_not_tool_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            def put(name, text):
                path = os.path.join(tmp, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(text)
            put("app.py", "a")
            put("kept.py", "k")
            before = run_eval.snapshot(tmp)
            put("app.py", "b")
            put("docs/map.md", "m")
            put(".agents/skills/archwright/SKILL.md", "s")
            put(".git/index", "g")
            put(".last-message.txt", "x")
            self.assertEqual(run_eval.changed_files(tmp, before), ["app.py", "docs/map.md"])

    def test_the_answer_file_is_kept_where_a_writing_agent_cannot_reach(self):
        folder = run_eval.private_folder()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.assertNotEqual(os.path.commonpath([os.path.realpath(folder), os.path.realpath(tempfile.gettempdir())]),
                            os.path.realpath(tempfile.gettempdir()))

    def test_only_a_regular_file_is_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret, link = os.path.join(tmp, "secret"), os.path.join(tmp, "answer")
            with open(secret, "w", encoding="utf-8") as handle:
                handle.write("token")
            self.assertEqual(run_eval.read_regular_file(secret), "token")
            try:
                os.symlink(secret, link)
            except (OSError, NotImplementedError):
                self.skipTest("symbolic links are not available")
            self.assertEqual(run_eval.read_regular_file(link), "")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_a_pipe_or_a_huge_file_cannot_stall_the_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkfifo(os.path.join(tmp, "pipe"))
            with open(os.path.join(tmp, "big"), "wb") as handle:
                handle.truncate(run_eval.MAX_SAVED_BYTES + 1)
            found = run_eval.snapshot(tmp)
            self.assertNotIn("pipe", found)
            self.assertEqual(found["big"], f"size:{run_eval.MAX_SAVED_BYTES + 1}")

    def test_a_linked_parent_folder_is_not_followed_when_collecting(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, outside = os.path.join(tmp, "work"), os.path.join(tmp, "outside")
            os.makedirs(work)
            os.makedirs(outside)
            with open(os.path.join(outside, "secret"), "w", encoding="utf-8") as handle:
                handle.write("token")
            try:
                os.symlink(outside, os.path.join(work, "docs"))
            except (OSError, NotImplementedError):
                self.skipTest("symbolic links are not available")
            self.assertIsNone(run_eval.read_inside(work, "docs/secret"))
            run_eval.save_changed(work, ["docs/secret"], os.path.join(tmp, "saved"))
            self.assertFalse(os.path.exists(os.path.join(tmp, "saved", "docs", "secret")))

    @unittest.skipUnless(os.path.isdir("/var/tmp"), "no /var/tmp here")
    def test_a_writing_run_works_where_its_folder_cannot_be_swapped(self):
        self.assertIsNone(run_eval.work_parent(False))
        parent = os.path.realpath(run_eval.work_parent(True))
        self.assertNotEqual(os.path.commonpath([parent, os.path.realpath("/tmp")]), os.path.realpath("/tmp"))


if __name__ == "__main__":
    unittest.main()
