import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "napkin.py")
sys.path.insert(0, os.path.dirname(SCRIPT))

import napkin as N  # noqa: E402


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


class NapkinTests(unittest.TestCase):
    def test_availability_budget(self):
        b = N.availability_budget(99.9)
        self.assertAlmostEqual(b["minutes_per_month"], 43.2, places=6)
        self.assertAlmostEqual(b["minutes_per_year"], 525.6, places=6)
        self.assertAlmostEqual(N.availability_budget(99.95)["minutes_per_month"], 21.6, places=6)

    def test_requests_per_second(self):
        daily = 100e6 * 100 / 30
        avg, peak = N.requests_per_second(daily, 3)
        self.assertAlmostEqual(avg, 3858.02, delta=0.01)
        self.assertAlmostEqual(peak, 3 * avg, places=6)

    def test_storage_tb(self):
        s = N.storage_tb(100e6 * 12 / 365, 500, 5, 3)
        self.assertAlmostEqual(s["raw_tb"], 3.0, delta=0.1)
        self.assertAlmostEqual(s["replicated_tb"], 3 * s["raw_tb"], places=9)

    def test_egress_gbit_s(self):
        avg, peak = N.egress_gbit_s(200e12)
        self.assertAlmostEqual(avg, 200e12 * 8 / 86400 / 1e9, places=6)
        self.assertAlmostEqual(peak, 3 * avg, places=6)

    def test_servers_needed(self):
        self.assertEqual(N.servers_needed(7000, 1000), 11)
        self.assertEqual(N.servers_needed(7000, 1000, headroom=0.0, spare=0), 7)

    def test_cache_avg_latency(self):
        self.assertAlmostEqual(N.cache_avg_latency_ms(0.8, 1, 20), 4.8, places=9)
        self.assertAlmostEqual(N.cache_avg_latency_ms(0.95, 1, 20), 1.95, places=9)

    def test_invalid_inputs_raise_value_error(self):
        for call in (
            lambda: N.availability_budget(100),
            lambda: N.availability_budget(0),
            lambda: N.requests_per_second(-1),
            lambda: N.requests_per_second(10, 0),
            lambda: N.storage_tb(10, 10, 0),
            lambda: N.servers_needed(10, 0),
            lambda: N.servers_needed(10, 5, headroom=1.0),
            lambda: N.cache_avg_latency_ms(1.2, 1, 2),
            lambda: N.cache_avg_latency_ms(0.5, -1, 2),
        ):
            with self.assertRaises(ValueError):
                call()

    def test_cli_avail_prints_formula_and_result(self):
        r = run("avail", "99.95")
        self.assertEqual(r.returncode, 0)
        self.assertIn("21.6", r.stdout)

    def test_cli_bad_input_exits_2_without_traceback(self):
        for args in (("avail", "abc"), ("avail", "150"), ("rps", "--daily", "-5"), ("servers", "--peak-rps", "10", "--per-server", "0")):
            r = run(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("error", r.stderr.lower())

    def test_cli_all_subcommands_run(self):
        cases = [
            ("rps", "--daily", "1e9"),
            ("storage", "--records-per-day", "1e6", "--bytes", "500", "--years", "5"),
            ("egress", "--daily-bytes", "2e14"),
            ("servers", "--peak-rps", "7000", "--per-server", "1000"),
            ("cache", "--hit-rate", "0.9", "--cache-ms", "1", "--db-ms", "20"),
        ]
        for args in cases:
            r = run(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertTrue(r.stdout.strip())


class ChainTests(unittest.TestCase):
    def test_series_multiplies(self):
        pct, _ = N.chain_availability(["99.9", "99.9", "99.9"])
        self.assertAlmostEqual(pct, 99.7003, places=3)

    def test_parallel_copies(self):
        pct, _ = N.chain_availability(["99x2"])
        self.assertAlmostEqual(pct, 99.99, places=6)

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            N.chain_availability(["101"])
        with self.assertRaises(ValueError):
            N.chain_availability(["99.9x0"])

    def test_cli(self):
        r = run("chain", "99.9", "99.95x2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("single point of failure", r.stdout)


if __name__ == "__main__":
    unittest.main()
