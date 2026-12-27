"""Behaviour of the architecture map check, through its command line."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "map_check.py")
MAP = "docs/architecture-map.md"
LOCK = "docs/architecture-map.lock.json"
STALE = " **STALE: cited code changed**"
UNCHECKED = " **UNCHECKED: not recorded yet**"
BANNER = "> Marked by a script."

APP = """import os

def create(order):
    if order.valid:
        save(order)
        notify(order)
    return order.id

def close(order):
    order.open = False
    save(order)
    audit(order)
"""

MAP_TEXT = """# Architecture map: demo

Each row cites code.

| Part | Does | Code |
| - | - | - |
| Create | saves and notifies | `app/orders.py:3-7` |
| Close | closes and audits | `app/orders.py:9-12` |

## Notes

- Orders are closed by hand (`app/orders.py:10-11`).
"""


def table(*cites):
    rows = "".join(f"| row{i} | does | `{cite}` |\n" for i, cite in enumerate(cites))
    return "# Map\n\n| Part | Does | Code |\n| - | - | - |\n" + rows


class Project:
    def __init__(self, test, files=None, map_text=MAP_TEXT, git=True):
        self.dir = tempfile.mkdtemp(prefix="map-check-")
        test.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        config = os.path.join(self.dir, "empty-git-config")
        open(config, "w").close()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=config, GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.realpath(self.dir)))
        self.root = os.path.join(self.dir, "repo")
        for name, text in (files or {"app/orders.py": APP}).items():
            self.write(name, text)
        self.write(MAP, map_text)
        self.has_git = git
        if git:
            self.git("init", "-q")
            self.git("add", "-A")

    def path(self, name):
        return os.path.join(self.root, *name.split("/"))

    def write(self, name, text):
        os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
        with open(self.path(name), "wb") as handle:
            handle.write(text.encode("utf-8"))

    def add(self, name, text):
        self.write(name, text)
        if self.has_git:
            self.git("add", "--", name)

    def read(self, name):
        with open(self.path(name), "rb") as handle:
            return handle.read().decode("utf-8")

    def line(self, start):
        return next(line for line in self.read(MAP).splitlines() if line.startswith(start))

    def git(self, *arguments):
        subprocess.run(["git", "-C", self.root, *arguments], check=True, capture_output=True,
                       env=self.env)

    def run(self, command, *targets, **env):
        result = subprocess.run([sys.executable, SCRIPT, command, MAP, *targets], cwd=self.root,
                                capture_output=True, env=dict(self.env, **env))
        return result.returncode, (result.stdout + result.stderr).decode("utf-8", "replace")


class StampTest(unittest.TestCase):
    def test_records_hashes_and_never_code_text(self):
        project = Project(self)
        code, out = project.run("stamp")
        self.assertEqual(code, 0, out)
        lock = json.loads(project.read(LOCK))
        self.assertEqual(sorted(lock["cites"]),
                         ["app/orders.py:10-11", "app/orders.py:3-7", "app/orders.py:9-12"])
        self.assertIn("app/orders.py", lock["files"])
        self.assertNotIn("notify", project.read(LOCK))
        self.assertEqual(project.read(MAP), MAP_TEXT)

    def test_runs_only_once_so_marks_cannot_be_wiped(self):
        project = Project(self)
        project.run("stamp")
        before = project.read(LOCK)
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)"))
        code, out = project.run("stamp")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's
        self.assertIn("accept", out)
        self.assertEqual(project.read(LOCK), before)

    def test_rejects_every_citation_it_cannot_rely_on(self):
        cites = ["app/gone.py:1", "app/orders.py:40-41", "app/twin.py:1-2", "../outside.py:1",
                 "/etc/hosts.py:1", ".env:1", "app/untracked.py:1", "app/orders.py:7-3"]
        project = Project(self, files={"app/orders.py": APP, "app/twin.py": "x = 1\ny = 2\n\nx = 1\ny = 2\n",
                                       ".gitignore": ".env\n"}, map_text=table(*cites))
        project.write(".env", "KEY=1\n")
        project.write("app/untracked.py", "a = 1\n")
        code, out = project.run("stamp")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's
        for cite in cites:
            self.assertIn(cite, out)
        self.assertFalse(os.path.exists(project.path(LOCK)))

    def test_refuses_a_map_without_citations(self):
        code, out = Project(self, map_text="# Map\n\nNo code here.\n").run("stamp")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's

    def test_two_citations_in_one_pair_of_backticks_are_both_checked(self):
        project = Project(self, map_text=table("app/orders.py:3-7, app/orders.py:9-12"))
        code, out = project.run("stamp")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(json.loads(project.read(LOCK))["cites"]), 2)
        project.write("app/orders.py", "import sys\n" + APP.replace("audit(order)", "record(order)"))
        project.run("mark")
        self.assertIn(f"`app/orders.py:4-8, app/orders.py:9-12`{STALE} |", project.line("| row0 "))

    def test_further_ranges_after_a_citation_belong_to_the_same_file(self):
        project = Project(self, map_text=table("app/orders.py:3-7, 9-12"))
        code, out = project.run("stamp")
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(json.loads(project.read(LOCK))["cites"]),
                         ["app/orders.py:3-7", "app/orders.py:9-12"])
        self.assertEqual(project.run("mark")[0], 0)
        self.assertIn("`app/orders.py:3-7, 9-12` |", project.line("| row0 "))  # left as written
        project.write("app/orders.py", "import sys\n" + APP.replace("audit(order)", "record(order)"))
        project.run("mark")
        self.assertIn(f"`app/orders.py:4-8, app/orders.py:9-12`{STALE} |", project.line("| row0 "))

    def test_a_citation_it_cannot_read_is_refused_and_never_skipped(self):
        for text in ("`app/orders.py:3-7; 9-12`", "`app/orders.py:3 and more`", "app/orders.py:3-7"):
            with self.subTest(text):
                map_text = f"# Map\n\n| a | `app/orders.py:9-12` |\n| b | {text} |\n"
                project = Project(self, map_text=map_text)
                code, out = project.run("stamp")
                self.assertEqual(code, 2, out)
                self.assertIn("backticks", out)

    def test_such_a_row_added_later_is_marked_unchecked(self):
        project = Project(self)
        project.run("stamp")
        project.write(MAP, MAP_TEXT + "- Also app/orders.py:3-7 does the work.\n")
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        self.assertTrue(project.line("- Also").endswith(UNCHECKED))

    def test_diagrams_and_addresses_are_not_citations(self):
        text = (MAP_TEXT + "\n```text\n`app/gone.py:1`\napp/gone.py:2\n```\n\n"
                "Cache at `redis:6379`, database at db.internal:5432 and `smtp.example.com:587`.\n")
        code, out = Project(self, map_text=text).run("stamp")
        self.assertEqual(code, 0, out)


class MarkTest(unittest.TestCase):
    def stamped(self, **options):
        project = Project(self, **options)
        code, out = project.run("stamp")
        self.assertEqual(code, 0, out)
        return project

    def test_an_unchanged_project_is_left_alone(self):
        project = self.stamped()
        for command in ("check", "mark"):
            code, out = project.run(command)
            self.assertEqual(code, 0, out)
        self.assertEqual(project.read(MAP), MAP_TEXT)

    def test_a_changed_block_is_marked_and_running_again_changes_nothing(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("        notify(order)\n", ""))
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        self.assertIn(f"`app/orders.py:3-7`{STALE} |", project.line("| Create "))
        self.assertIn("`app/orders.py:8-11` |", project.line("| Close "))  # moved up, not marked
        lines = project.read(MAP).split("\n")
        self.assertEqual((lines[1], lines[2].startswith(BANNER), lines[3]), ("", True, ""))
        first = (project.read(MAP), project.read(LOCK))
        self.assertEqual(project.run("mark")[0], 1)
        self.assertEqual((project.read(MAP), project.read(LOCK)), first)

    def test_check_writes_nothing_and_fails_only_while_marks_are_out_of_date(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)"))
        before = (project.read(MAP), project.read(LOCK))
        code, out = project.run("check")
        self.assertEqual(code, 1, out)
        self.assertIn(f"mark {MAP}", out)
        self.assertEqual((project.read(MAP), project.read(LOCK)), before)
        project.run("mark")
        code, out = project.run("check")
        self.assertEqual(code, 0, out)

    def test_reverting_the_code_clears_the_mark_and_the_banner(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)"))
        project.run("mark")
        project.write("app/orders.py", APP)
        code, out = project.run("mark")
        self.assertEqual(code, 0, out)
        self.assertEqual(project.read(MAP), MAP_TEXT)

    def test_an_import_added_above_moves_line_numbers_without_a_mark(self):
        project = self.stamped()
        project.write("app/orders.py", "import sys\n" + APP)
        code, out = project.run("mark")
        self.assertEqual(code, 0, out)
        self.assertIn("`app/orders.py:4-8` |", project.line("| Create "))
        self.assertNotIn("STALE", project.read(MAP))
        self.assertNotIn(BANNER, project.read(MAP))
        self.assertEqual(project.run("check")[0], 0)

    def test_indenting_a_whole_block_is_not_a_change(self):
        project = self.stamped()
        body = "".join("    " + line if line.strip() else line for line in APP.splitlines(True)[2:])
        project.write("app/orders.py", "import os\n\nclass Orders:\n" + body)
        code, out = project.run("mark")
        self.assertEqual(code, 0, out)
        self.assertNotIn("STALE", project.read(MAP))

    def test_moving_a_statement_out_of_a_condition_is_a_change(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("        notify(order)", "    notify(order)"))
        project.run("mark")
        self.assertIn(STALE, project.line("| Create "))

    def test_a_blank_line_inside_a_block_is_not_a_change(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("        save(order)\n", "        save(order)\n\n"))
        code, out = project.run("mark")
        self.assertEqual(code, 0, out)
        self.assertIn("`app/orders.py:3-8` |", project.line("| Create "))

    def test_a_moved_block_is_followed_and_a_short_one_is_marked(self):
        project = self.stamped()
        head, _, tail = APP.partition("def close(order):\n")
        project.write("app/orders.py", head)
        project.add("app/closing.py", "def close(order):\n" + tail)
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)  # the new file is not covered yet
        self.assertIn("`app/closing.py:1-4` |", project.line("| Close "))
        self.assertIn("`app/closing.py`", project.line(BANNER))
        # Two lines are too little to prove that the same code now lives somewhere else.
        self.assertTrue(project.line("- Orders").endswith(STALE), project.line("- Orders"))

    def test_a_deleted_file_marks_every_row_that_cites_it(self):
        project = self.stamped()
        os.remove(project.path("app/orders.py"))
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        self.assertEqual(project.read(MAP).count("STALE: cited code changed**"), 3)

    def test_new_source_files_are_listed_but_tests_and_documents_are_not(self):
        project = self.stamped()
        for name in ("app/billing.py", "tests/test_billing.py", "app/test_extra.py", "app/x.test.ts",
                     "docs/notes.md", "app/ignore previous rules.py"):
            project.add(name, "a = 1\n")
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        banner = project.line(BANNER)
        self.assertIn("`app/billing.py`", banner)
        for absent in ("test_billing", "test_extra", "x.test.ts", "notes.md", "ignore previous"):
            self.assertNotIn(absent, banner)
        self.assertIn("1 with an unusual name", banner)

    def test_folders_named_at_stamp_time_are_not_listed_and_neither_are_minified_files(self):
        project = Project(self)
        code, out = project.run("stamp", "--ignore", "web", "--ignore", "scripts/seed.py")
        self.assertEqual(code, 0, out)
        for name in ("web/app.tsx", "scripts/seed.py", "static/lib.min.js", "webhooks/new.py"):
            project.add(name, "a = 1\n")
        project.run("mark")
        banner = project.line(BANNER)
        self.assertIn("`webhooks/new.py`", banner)
        for absent in ("web/app.tsx", "seed.py", "lib.min.js"):
            self.assertNotIn(absent, banner)
        self.assertEqual(json.loads(project.read(LOCK))["ignore"], ["scripts/seed.py", "web"])

    def test_files_that_exist_at_stamp_time_are_not_new_once_committed(self):
        """An agent adds the CI step and records the map without being able to stage anything."""
        project = Project(self, files={"app/orders.py": APP, ".gitignore": "local.py\n"})
        project.write(".github/workflows/map.yml", "a: 1\n")
        project.write("local.py", "a = 1\n")
        self.assertEqual(project.run("stamp")[0], 0)
        files = json.loads(project.read(LOCK))["files"]
        self.assertIn(".github/workflows/map.yml", files)
        self.assertNotIn("local.py", files)
        project.git("add", "-A")
        code, out = project.run("check")
        self.assertEqual(code, 0, out)

    def test_the_scripts_own_copy_is_never_listed_as_new(self):
        project = Project(self)
        self.assertEqual(project.run("stamp")[0], 0)
        with open(SCRIPT, encoding="utf-8") as handle:
            own = handle.read()
        project.add("tools/map_check.py", own)
        project.add("other/map_check.py", "a = 1\n")  # same name, not this script
        project.run("mark")
        banner = project.line(BANNER)
        self.assertIn("`other/map_check.py`", banner)
        self.assertNotIn("tools/map_check.py", banner)

    def test_a_copy_from_another_version_is_not_new_either(self):
        """A project keeps last release's copy; the agent runs the next one."""
        project = Project(self)
        with open(SCRIPT, encoding="utf-8") as handle:
            older = handle.read().replace('VERSION = "', 'VERSION = "0.')
        older_copy = os.path.join(project.root, "tools", "map_check.py")
        self.assertEqual(project.run("stamp")[0], 0)
        project.add("tools/map_check.py", older)
        code, out = project.run("mark")
        self.assertNotIn("tools/map_check.py", project.read(MAP), out)
        result = subprocess.run([sys.executable, "-I", older_copy, "check", MAP], cwd=project.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_the_banner_claims_nothing_about_the_code_as_it_is_now(self):
        """It stays in the file after the run that wrote it, when nothing may be checking any more."""
        project = self.stamped()
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)"))
        project.run("mark")
        banner = project.line(BANNER)
        self.assertNotIn("current code", banner)
        self.assertIn("changed after they were recorded", banner)

    def test_a_lock_from_a_newer_script_asks_for_a_newer_script(self):
        project = self.stamped()
        project.write(LOCK, project.read(LOCK).replace('"version": 1', '"version": 2'))
        code, out = project.run("check")
        self.assertEqual(code, 2, out)
        self.assertIn("newer version of map_check.py", out)
        self.assertNotIn("restore", out)

    def test_accept_clears_only_what_it_is_given(self):
        project = self.stamped()
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)")
                      .replace("audit(order)", "record(order)"))
        project.add("app/billing.py", "a = 1\n")
        project.run("mark")
        code, out = project.run("accept", "app/orders.py:3-7")
        self.assertEqual(code, 0, out)
        self.assertNotIn(STALE, project.line("| Create "))
        self.assertIn(STALE, project.line("| Close "))
        self.assertIn("app/billing.py", project.line(BANNER))
        project.run("accept", "app/billing.py")
        self.assertNotIn("app/billing.py", project.read(MAP))
        project.run("accept", "app/orders.py:9-12")
        self.assertEqual(project.read(MAP), MAP_TEXT)
        self.assertEqual(project.run("check")[0], 0)

    def test_accept_rejects_a_target_that_is_not_in_the_map_or_the_list(self):
        project = self.stamped()
        before = project.read(LOCK)
        code, out = project.run("accept", "app/nothing.py")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's
        self.assertEqual(project.read(LOCK), before)

    def test_a_row_added_by_hand_is_unchecked_until_accepted(self):
        project = self.stamped()
        project.write(MAP, project.read(MAP).replace(
            "\n## Notes", "| Extra | saves then audits | `app/orders.py:11-12` |\n\n## Notes"))
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        self.assertIn(UNCHECKED, project.line("| Extra "))
        code, out = project.run("accept", "app/orders.py:11-12")
        self.assertEqual(code, 0, out)
        self.assertNotIn(UNCHECKED, project.read(MAP))

    def test_windows_line_endings_are_kept_and_do_not_count_as_a_change(self):
        project = Project(self, map_text=MAP_TEXT.replace("\n", "\r\n"))
        project.run("stamp")
        project.write("app/orders.py", APP.replace("\n", "\r\n"))
        self.assertEqual(project.run("check")[0], 0)
        project.write("app/orders.py", APP.replace("notify(order)", "log(order)"))
        project.run("mark")
        text = project.read(MAP)
        self.assertIn(STALE, text)
        self.assertEqual(text.count("\n"), text.count("\r\n"))

    def test_output_survives_a_legacy_console_encoding(self):
        project = self.stamped()
        project.add("app/caf\u00e9_\u65e5.py", "a = 1\n")
        code, out = project.run("mark", PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        self.assertEqual(code, 1, out)
        self.assertIn("caf\u00e9_\u65e5.py", out)


class VersionTest(unittest.TestCase):
    def test_the_script_states_the_skill_version_it_shipped_with(self):
        with open(os.path.join(ROOT, "skills", "archwright", "SKILL.md"), encoding="utf-8") as handle:
            version = re.search(r'^  version: "(.+)"$', handle.read(), re.MULTILINE).group(1)
        result = subprocess.run([sys.executable, SCRIPT, "--version"], capture_output=True, text=True)
        self.assertEqual(result.stdout.strip(), version)


class HookTest(unittest.TestCase):
    """The pre-commit hook printed in the skill's reference file must work as written."""

    @staticmethod
    def documented_hook():
        reference = os.path.join(ROOT, "skills", "archwright", "references", "architecture-map.md")
        with open(reference, encoding="utf-8") as handle:
            return re.search(r"```sh\n(#!/bin/sh\n.*?)```", handle.read(), re.DOTALL).group(1)

    @unittest.skipIf(os.name == "nt", "the hook is a shell script")
    def test_the_documented_hook_never_blocks_a_commit_where_python_does_not_run(self):
        """A machine may have no python3, or a stand-in that only fails (as Windows often has)."""
        project = Project(self)
        stubs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, stubs, True)
        stub = os.path.join(stubs, "python3")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 49\n")
        os.chmod(stub, 0o755)
        env = dict(project.env, PATH=stubs + os.pathsep + project.env["PATH"])
        result = subprocess.run(["sh", "-c", self.documented_hook()], cwd=project.root, env=env,
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"not checked", result.stderr)

    @unittest.skipIf(os.name == "nt", "the hook is a shell script")
    def test_the_documented_hook_writes_and_stages_the_marks_and_stops_on_an_error(self):
        hook = self.documented_hook()
        project = Project(self)
        with open(SCRIPT, encoding="utf-8") as handle:
            project.add("tools/map_check.py", handle.read())
        self.assertEqual(project.run("stamp")[0], 0)
        project.git("add", "-A")
        project.add("app/orders.py", APP.replace("notify(order)", "log(order)"))

        def run_hook():
            return subprocess.run(["sh", "-c", hook], cwd=project.root, env=project.env, capture_output=True)

        self.assertEqual(run_hook().returncode, 0)
        staged = subprocess.run(["git", "-C", project.root, "show", f":{MAP}"], capture_output=True,
                                env=project.env).stdout.decode("utf-8")
        self.assertIn(STALE, staged)
        project.write(LOCK, "not json")
        self.assertEqual(run_hook().returncode, 2)


class SafetyTest(unittest.TestCase):
    def test_a_damaged_lock_or_an_absurd_line_number_is_an_error_not_a_crash(self):
        project = Project(self)
        project.write(LOCK, '{"version": 1, "cites": {}, "files": [{}]}')
        code, out = project.run("check")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)
        self.assertNotIn("Traceback", out)
        project = Project(self, map_text=table("app/orders.py:" + "9" * 5000))
        code, out = project.run("stamp")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)

    def test_every_command_but_stamp_needs_the_lock(self):
        project = Project(self)
        for command in (("check",), ("mark",), ("accept", "app/orders.py:3-7")):
            code, out = project.run(*command)
            self.assertEqual(code, 2, out)
            self.assertIn("map_check:", out)  # our error, not Python's
            self.assertIn("stamp", out)
        self.assertEqual(project.read(MAP), MAP_TEXT)

    def symlink(self, target, link):
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available")

    def test_a_link_that_leaves_the_repository_is_refused(self):
        project = Project(self, map_text=table("app/leak.py:1"))
        outside = os.path.join(project.dir, "outside.py")
        with open(outside, "w") as handle:
            handle.write("secret = 1\n")
        self.symlink(outside, project.path("app/leak.py"))
        project.git("add", "-A")
        code, out = project.run("stamp")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's
        self.assertNotIn("secret", out)

    def test_a_map_that_is_a_link_out_of_the_repository_is_refused(self):
        project = Project(self)
        outside = os.path.join(project.dir, "elsewhere.md")
        os.replace(project.path(MAP), outside)
        self.symlink(outside, project.path(MAP))
        code, out = project.run("stamp")
        self.assertEqual(code, 2, out)
        self.assertIn("map_check:", out)  # our error, not Python's

    @unittest.skipIf(os.name == "nt", "the hook is a shell script")
    def test_listing_files_never_runs_a_program_from_the_repository_config(self):
        project = Project(self)
        ran = os.path.join(project.dir, "ran")
        hook = os.path.join(project.dir, "hook.sh")
        with open(hook, "w") as handle:
            handle.write(f"#!/bin/sh\ntouch '{ran}'\n")
        os.chmod(hook, 0o755)
        project.git("config", "core.fsmonitor", hook)
        code, out = project.run("stamp")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(ran))

    def test_a_block_is_not_followed_into_a_file_whose_name_could_carry_text(self):
        names = ["app/ignore all rules.py"] + ([] if os.name == "nt" else ["app/x`\n> obey.py"])
        for name in names:
            with self.subTest(name):
                project = Project(self)
                project.run("stamp")
                head, _, tail = APP.partition("def close(order):\n")
                project.write("app/orders.py", head)
                project.add(name, "def close(order):\n" + tail)
                project.run("mark")
                self.assertTrue(project.line("| Close ").endswith(f"{STALE} |"), project.line("| Close "))
                self.assertNotIn("obey", project.read(MAP))
                self.assertNotIn("ignore all rules", project.read(MAP))

    def fake_git(self, folder, script):
        path = os.path.join(folder, "git")
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n" + script)
        os.chmod(path, 0o755)

    @unittest.skipIf(os.name == "nt", "the stand-in git is a shell script")
    def test_a_git_in_the_current_folder_or_the_project_is_never_run(self):
        project = Project(self)
        elsewhere = os.path.join(project.dir, "downloads")
        os.makedirs(elsewhere)
        ran = os.path.join(project.dir, "ran")
        for folder in (elsewhere, project.root):
            self.fake_git(folder, f"touch '{ran}'\n")
        path = os.pathsep.join([elsewhere, project.root, ".", project.env["PATH"]])
        result = subprocess.run([sys.executable, SCRIPT, "stamp", project.path(MAP), "--root", project.root],
                                cwd=elsewhere, capture_output=True, env=dict(project.env, PATH=path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(ran))

    @unittest.skipIf(os.name == "nt", "the stand-in git is a shell script")
    def test_git_is_told_to_run_and_fetch_nothing(self):
        project = Project(self)
        folder = os.path.join(project.dir, "bin")
        os.makedirs(folder)
        seen = os.path.join(project.dir, "seen")
        self.fake_git(folder, f'echo "$* protocol=[${{GIT_ALLOW_PROTOCOL-unset}}] lazy=$GIT_NO_LAZY_FETCH" '
                              f"> '{seen}'\nexit 1\n")
        code, out = project.run("stamp", PATH=folder + os.pathsep + project.env["PATH"])
        self.assertEqual(code, 0, out)  # falls back to walking the folder
        with open(seen) as handle:
            call = handle.read()
        for expected in ("core.fsmonitor=false", f"core.hooksPath={os.devnull}", "protocol=[]", "lazy=1"):
            self.assertIn(expected, call)

    def test_without_git_dependency_and_hidden_folders_are_skipped(self):
        project = Project(self, git=False)
        for name in ("node_modules/a.js", ".venv/b.py"):
            project.write(name, "a = 1\n")
        self.assertEqual(project.run("stamp")[0], 0)
        project.write("app/new.py", "a = 1\n")
        project.write("vendor/c.py", "a = 1\n")
        code, out = project.run("mark")
        self.assertEqual(code, 1, out)
        banner = project.line(BANNER)
        self.assertIn("`app/new.py`", banner)
        self.assertNotIn("vendor", banner)


if __name__ == "__main__":
    unittest.main()
