import os
import subprocess
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "tools", "install.sh")


def run(*args, cwd=None, home=None):
    env = dict(os.environ)
    if home:
        env["HOME"] = home
    return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, cwd=cwd, env=env)


@unittest.skipIf(os.name == "nt", "install.sh is a Unix shell installer; Windows is not a target")
class InstallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_dry_run_prints_plan_and_copies_nothing(self):
        dest = os.path.join(self.tmp, "skills")
        r = run("--agent", "generic", "--dest", dest, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would copy", r.stdout)
        self.assertFalse(os.path.exists(dest))

    def test_install_copies_skill_without_pycache(self):
        dest = os.path.join(self.tmp, "skills")
        r = run("--agent", "generic", "--dest", dest)
        self.assertEqual(r.returncode, 0, r.stderr)
        target = os.path.join(dest, "archwright")
        self.assertTrue(os.path.isfile(os.path.join(target, "SKILL.md")))
        self.assertTrue(os.path.isfile(os.path.join(target, "scripts", "lint_output.py")))
        for _folder, dirs, _files in os.walk(target):
            self.assertNotIn("__pycache__", dirs)

    def test_refuses_to_overwrite_without_force(self):
        dest = os.path.join(self.tmp, "skills")
        self.assertEqual(run("--agent", "generic", "--dest", dest).returncode, 0)
        again = run("--agent", "generic", "--dest", dest)
        self.assertEqual(again.returncode, 1)
        self.assertIn("already exists", again.stderr)
        self.assertEqual(run("--agent", "generic", "--dest", dest, "--force").returncode, 0)

    def test_agent_paths(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        cases = {
            ("claude", "user"): os.path.join(home, ".claude", "skills", "archwright"),
            ("codex", "user"): os.path.join(home, ".agents", "skills", "archwright"),
            ("gemini", "user"): os.path.join(home, ".agents", "skills", "archwright"),
            ("cursor", "user"): os.path.join(home, ".agents", "skills", "archwright"),
            ("antigravity", "user"): os.path.join(home, ".gemini", "config", "skills", "archwright"),
        }
        for (agent, scope), expected in cases.items():
            r = run("--agent", agent, "--scope", scope, "--dry-run", home=home)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(expected, r.stdout)
        proj = os.path.join(self.tmp, "proj")
        os.makedirs(proj)
        r = run("--agent", "claude", "--scope", "project", "--dry-run", cwd=proj, home=home)
        self.assertIn(os.path.join(proj, ".claude", "skills", "archwright"), r.stdout)
        r = run("--agent", "opencode", "--scope", "project", "--dry-run", cwd=proj, home=home)
        self.assertIn(os.path.join(proj, ".agents", "skills", "archwright"), r.stdout)
        self.assertEqual(run("--agent", "opencode", "--scope", "user", "--dry-run", home=home).returncode, 2)

    def test_bad_arguments_exit_2(self):
        self.assertEqual(run("--agent", "nope").returncode, 2)
        self.assertEqual(run("--agent", "generic").returncode, 2)  # needs --dest


if __name__ == "__main__":
    unittest.main()
