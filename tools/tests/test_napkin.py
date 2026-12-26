import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(ROOT, "skills", "archwright", "scripts", "napkin.py")
sys.path.insert(0, os.path.dirname(SCRIPT))

import napkin as N  # noqa: E402


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, encoding="utf-8")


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
        # Binary floats can make an exact integer ratio look like n + 1 ulp; the
        # ceiling must not add a server for that rounding artifact.
        self.assertEqual(N.servers_needed(0.07, 0.01, headroom=0.0, spare=0), 7)
        self.assertEqual(N.servers_needed(0.63, 0.1, headroom=0.1, spare=0), 7)

    def test_cache_avg_latency(self):
        self.assertAlmostEqual(N.cache_avg_latency_ms(0.8, 1, 20), 4.8, places=9)
        self.assertAlmostEqual(N.cache_avg_latency_ms(0.95, 1, 20), 1.95, places=9)

    def test_invalid_inputs_raise_value_error(self):
        for call in (
            lambda: N.availability_budget(100),
            lambda: N.availability_budget(0),
            lambda: N.availability_budget(float("nan")),
            lambda: N.requests_per_second(-1),
            lambda: N.requests_per_second(float("inf")),
            lambda: N.requests_per_second(10, 0),
            lambda: N.storage_tb(10, 10, 0),
            lambda: N.storage_tb(10, 10, 5, replication=2.5),
            lambda: N.storage_tb(10, 10, 5, replication=True),
            lambda: N.servers_needed(10, 0),
            lambda: N.servers_needed(10, 5, headroom=1.0),
            lambda: N.cache_avg_latency_ms(1.2, 1, 2),
            lambda: N.cache_avg_latency_ms(0.5, -1, 2),
        ):
            with self.assertRaises(ValueError):
                call()

    def test_percent_convert_and_growth(self):
        self.assertAlmostEqual(N.percent(231, 1000), 23.1, places=9)
        self.assertEqual(N.convert_time(1, "days", "seconds"), 86_400)
        self.assertEqual(N.convert_time(86_400, "seconds", "days"), 1)
        self.assertEqual(N.convert_time(0, "days", "seconds"), 0)
        self.assertAlmostEqual(N.growth(100, 0.2, 3), 172.8, places=9)
        self.assertEqual(N.growth(100, 0, 10), 100)

    def test_percent_convert_growth_reject_bad_input(self):
        for call in (
            lambda: N.percent(1, 0),
            lambda: N.percent(float("nan"), 10),
            lambda: N.convert_time(1, "fortnights", "days"),
            lambda: N.convert_time(-1, "days", "hours"),
            lambda: N.growth(100, -1.5, 2),
            lambda: N.growth(100, 0.2, -1),
            lambda: N.growth(2, 1, 1e308),
        ):
            with self.assertRaises(ValueError):
                call()

    def test_structured_check_passes_kafka_rates(self):
        record = {
            "requirement": "Kafka throughput",
            "assumptions": ["daily 100,000 orders", "peak factor 10"],
            "records": [
                {"id": "C1", "quantity": "average rate", "unit": "orders/s",
                 "operation": "rps", "inputs": {"daily": 100000, "peak_factor": 10},
                 "displayed": {"average": 1.16, "peak": 12}},
                {"id": "C2", "quantity": "time conversion", "unit": "seconds",
                 "operation": "convert", "inputs": {"value": 1, "from": "days", "to": "seconds"},
                 "displayed": {"value": 86400}},
            ],
        }
        report = N.validate_records(record)
        self.assertTrue(report["ok"], report)

    def test_structured_check_detects_invented_rate(self):
        record = {
            "requirement": "Wrong arithmetic",
            "records": [
                {"id": "C1", "quantity": "average rate", "unit": "orders/s",
                 "operation": "rps", "inputs": {"daily": 100000, "peak_factor": 10},
                 "displayed": {"average": 12}},
            ],
        }
        report = N.validate_records(record)
        self.assertFalse(report["ok"])
        self.assertEqual(report["results"][0]["status"], "FAIL")

    def test_structured_check_compares_availability_in_points(self):
        base = {
            "requirement": "Availability",
            "records": [{
                "id": "C1", "quantity": "path", "unit": "percent", "operation": "chain",
                "inputs": {"parts": ["99.99", "99.99x2"]}, "displayed": {"availability_pct": 99.99},
            }],
        }
        self.assertTrue(N.validate_records(base)["ok"])
        base["records"][0]["displayed"]["availability_pct"] = 99.0
        self.assertFalse(N.validate_records(base)["ok"])  # 5% relative would have passed

    def test_structured_check_rejects_malformed_records(self):
        bad = [
            {},
            {"requirement": "x"},
            {"requirement": "x", "records": [{}]},
            {"requirement": "x", "extra": 1, "records": [{"id": "C1", "quantity": "q", "unit": "s",
                "operation": "convert", "inputs": {"value": 1, "from": "days", "to": "seconds"},
                "displayed": {"value": 86400}}]},
            {"requirement": "x", "records": [{"id": "C1", "quantity": "q", "unit": "GB",
                "operation": "rps", "inputs": {"daily": 100000},
                "displayed": {"average": 1.16}}]},
            {"requirement": "x", "records": [{"id": "C1", "quantity": "q", "unit": "percent",
                "operation": "percent", "inputs": {"part": 1, "whole": 1, "extra": 1},
                "displayed": {"percent": 100}}]},
            {"requirement": "x", "records": [{"id": "C1", "quantity": "q", "unit": "percent",
                "operation": "percent", "inputs": {"part": 1, "whole": 1},
                "displayed": {"percent": 100, "other": 1}}]},
            {"requirement": "x", "records": [{"id": "C1", "quantity": "q", "unit": "percent",
                "operation": "percent", "inputs": {"part": 1, "whole": 1},
                "displayed": {"percent": 100}, "status": "PASS"}]},
            {"requirement": "x", "records": [{"quantity": "q", "unit": "percent",
                "operation": "percent", "inputs": {"part": 1, "whole": 1},
                "displayed": {"percent": 100}}]},
            {"requirement": "x", "records": [{"id": "C1", "quantity": "q", "unit": "u",
                                             "operation": "percent",
                                             "inputs": {"part": 1, "whole": 0},
                                             "displayed": {"percent": 1}}]},
        ]
        for data in bad:
            with self.assertRaises(ValueError, msg=data):
                N.validate_records(data)

    def test_structured_check_unit_match_and_tolerance_boundaries(self):
        chain = {
            "requirement": "path availability",
            "records": [{
                "id": "C1", "quantity": "path", "unit": "percent", "operation": "chain",
                "inputs": {"parts": ["99.9", "99.9x2"]},
                "displayed": {"availability_pct": 99.899001, "minutes_per_month": 43.63},
            }],
        }
        self.assertTrue(N.validate_records(chain)["ok"], N.validate_records(chain))
        # A tiny wrong value must fail; a broad absolute floor would have accepted it.
        tiny = {
            "requirement": "share",
            "records": [{
                "id": "C1", "quantity": "share", "unit": "percent", "operation": "percent",
                "inputs": {"part": 1, "whole": 1_000_000},
                "displayed": {"percent": 0.004},
            }],
        }
        self.assertFalse(N.validate_records(tiny)["ok"])
        tiny["records"][0]["displayed"]["percent"] = 0.0001
        self.assertTrue(N.validate_records(tiny)["ok"])
        tiny["records"][0]["displayed"]["percent"] = 0.0002
        tiny["records"][0]["tolerance"] = 0
        self.assertFalse(N.validate_records(tiny)["ok"])

    def test_chain_near_100_rejected_cleanly(self):
        with self.assertRaises(ValueError):
            N.chain_availability(["99.9999999999999999"])
        with self.assertRaises(ValueError):
            N.validate_records({
                "requirement": "r",
                "records": [{"id": "C1", "quantity": "q", "unit": "percent",
                             "operation": "chain",
                             "inputs": {"parts": ["99.9999999999999999"]},
                             "displayed": {"availability_pct": 100}}],
            })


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
            N.chain_availability(["100"])
        with self.assertRaises(ValueError):
            N.chain_availability(["99.9x0"])
        with self.assertRaises(ValueError):
            N.chain_availability(["99.9x1.5"])
        with self.assertRaises(ValueError):
            N.chain_availability(["nan"])

    def test_cli(self):
        r = run("chain", "99.9", "99.95x2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("single point of failure", r.stdout)

    def test_cli_does_not_claim_spof_when_every_part_is_redundant(self):
        r = run("chain", "99.9x2", "99.95x3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("single point of failure", r.stdout)
        self.assertIn("every component has at least two copies", r.stdout)

    def test_cli_check_exit_codes(self):
        import tempfile
        good = {"requirement": "r", "records": [{"id": "C1", "quantity": "q", "unit": "s",
                "operation": "convert", "inputs": {"value": 1, "from": "days", "to": "seconds"},
                "displayed": {"value": 86400}}]}
        bad = {"requirement": "r", "records": [{"id": "C1", "quantity": "q", "unit": "s",
               "operation": "convert", "inputs": {"value": 1, "from": "days", "to": "seconds"},
               "displayed": {"value": 1000}}]}
        for payload, code in ((good, 0), (bad, 1)):
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
                import json
                json.dump(payload, handle)
                path = handle.name
            try:
                r = run("check", path)
                self.assertEqual(r.returncode, code, (r.stdout, r.stderr))
            finally:
                os.unlink(path)



if __name__ == "__main__":
    unittest.main()
