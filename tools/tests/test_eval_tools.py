import json
import os
import tempfile
import unittest

import sys
TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, TOOLS)

import agreement  # noqa: E402
import blind_packets  # noqa: E402
import eval_manifest as em  # noqa: E402
import run_eval  # noqa: E402


class ManifestTests(unittest.TestCase):
    def test_manifest_contains_hashes_for_every_scenario(self):
        manifest = em.build_manifest()
        self.assertEqual(manifest["schema"], em.MANIFEST_SCHEMA)
        self.assertEqual(manifest["rubric"]["version"], "2.0")
        self.assertEqual(len(manifest["rubric"]["sha256"]), 64)
        self.assertIn("S-01", manifest["scenarios"])
        item = manifest["scenarios"]["S-01"]
        self.assertEqual(item["prompt_sha256"], em.sha256_text(em.scenario_prompt("S-01")))
        self.assertEqual(len(item["file_sha256"]), 64)

    def test_metadata_round_trip_and_verification(self):
        prompt = em.scenario_prompt("S-01")
        meta = run_eval.build_metadata("S-01", "codex", "skill", 1, prompt, 0, 12.0, "")
        header = run_eval.build_header(meta, prompt)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as h:
            h.write(header + "Answer\n")
            path = h.name
        try:
            parsed = em.result_metadata(header + "Answer\n")
            self.assertEqual(parsed["scenario"], "S-01")
            self.assertEqual(parsed["variant"], "skill")
            self.assertEqual(parsed["prompt_sha256"], em.sha256_text(prompt))
            self.assertEqual(em.verify_result(path), [])
            # a stale prompt hash must be reported
            meta["prompt_sha256"] = "0" * 64
            with open(path, "w", encoding="utf-8") as h:
                h.write(run_eval.build_header(meta, prompt) + "Answer\n")
            problems = em.verify_result(path)
            self.assertTrue(any(p.startswith("ERROR") and "prompt hash" in p for p in problems), problems)
        finally:
            os.unlink(path)

    def test_legacy_header_is_flagged_not_called_verified(self):
        text = ("<!-- scenario: S-01 | agent: codex | variant: baseline | run: 1\n"
                "     date: 2026-12-02 | exit: 0 | seconds: 3 | skill: none\n"
                "     prompt: Design a URL shortener. -->\n\nAnswer\n")
        meta = em.result_metadata(text)
        self.assertEqual(meta["_format"], "legacy")
        self.assertEqual(meta["scenario"], "S-01")
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as h:
            h.write(text)
            path = h.name
        try:
            problems = em.verify_result(path)
            self.assertEqual(len(problems), 1)
            self.assertTrue(problems[0].startswith("WARN"))
        finally:
            os.unlink(path)


class BlindPacketTests(unittest.TestCase):
    def test_strip_answer_removes_all_leading_metadata(self):
        text = ("<!-- legacy -->\n<!-- eval-metadata {\"scenario\": \"S-01\"} -->\n\n\n## 1. Real\nbody\n")
        self.assertEqual(blind_packets.strip_answer(text), "## 1. Real\nbody\n")

    def test_packet_hides_metadata_and_is_deterministic(self):
        with tempfile.TemporaryDirectory() as d:
            a = os.path.join(d, "S-01-codex-run1.md")
            b = os.path.join(d, "S-01-claude-run2.md")
            with open(a, "w", encoding="utf-8") as h:
                h.write("<!-- scenario: S-01 | agent: codex | variant: baseline | run: 1 -->\nAnswer A\n")
            with open(b, "w", encoding="utf-8") as h:
                h.write("<!-- scenario: S-01 | agent: claude | variant: skill | run: 2 -->\nAnswer B\n")
            p1, k1 = blind_packets.make_packet([a, b], "seed-1", "out")
            p2, k2 = blind_packets.make_packet([a, b], "seed-1", "out")
            self.assertEqual(p1, p2)
            self.assertEqual(k1, k2)
            self.assertEqual(len(p1["items"]), 2)
            self.assertEqual(len(p1["cases"]), 1)
            self.assertTrue(all(item["packet_id"].startswith("P-") for item in p1["items"]))
            self.assertTrue(all(item["case_id"].startswith("C-") for item in p1["items"]))
            self.assertNotIn("codex", json.dumps(p1))
            self.assertIn("codex", json.dumps(k1))
            answers = {}
            for item in p1["items"]:
                source = k1["items"][item["packet_id"]]["source"]
                path = source if os.path.isabs(source) else os.path.join(blind_packets.ROOT, source)
                with open(path, encoding="utf-8") as handle:
                    answers[item["packet_id"]] = blind_packets.strip_answer(handle.read())
            self.assertEqual(sorted(answers.values()), ["Answer A\n", "Answer B\n"])
            p3, _ = blind_packets.make_packet([a, b], "seed-2", "out")
            self.assertNotEqual([i["packet_id"] for i in p1["items"]],
                                [i["packet_id"] for i in p3["items"]])

    def test_write_packet_refuses_nonempty_without_force(self):
        packet = {"schema": 1, "seed": "s", "instructions": "", "cases": {},
                  "items": [{"packet_id": "P-1", "case_id": "C-1", "answer_file": "answers/P-1.md",
                             "answer_sha256": "x", "answer_chars": 1}]}
        key = {"schema": 1, "seed": "s", "output": "o", "warning": "", "items": {}}
        with tempfile.TemporaryDirectory() as d:
            blind_packets.write_packet(packet, key, {"P-1": "Answer\n"}, d)
            with self.assertRaises(ValueError):
                blind_packets.write_packet(packet, key, {"P-1": "Answer\n"}, d)
            blind_packets.write_packet(packet, key, {"P-1": "Answer\n"}, d, force=True)


class AgreementTests(unittest.TestCase):
    def test_cohen_kappa_known_example(self):
        a = [1, 1, 1, 1, 1, 0, 0, 0, 0, 0]
        b = [1, 1, 1, 1, 0, 0, 0, 0, 0, 1]
        records = []
        for i, (x, y) in enumerate(zip(a, b), start=1):
            records.append({"scorer": "A", "case_id": f"C{i}", "dimension": "correctness", "score": x})
            records.append({"scorer": "B", "case_id": f"C{i}", "dimension": "correctness", "score": y})
        result = agreement.cohen_kappa(records, weights="none")
        self.assertAlmostEqual(result["kappa"], 0.6, places=6)
        self.assertAlmostEqual(result["percent_agreement"], 80.0, places=3)
        self.assertEqual(result["n_pairs"], 10)

    def test_weighted_kappa_perfect_and_symmetric(self):
        records = []
        for i, score in enumerate([0, 1, 2, 3, 4], start=1):
            records.append({"scorer": "A", "case_id": f"C{i}", "dimension": "correctness", "score": score})
            records.append({"scorer": "B", "case_id": f"C{i}", "dimension": "correctness", "score": score})
        self.assertAlmostEqual(agreement.cohen_kappa(records, "quadratic")["kappa"], 1.0, places=6)
        mixed = []
        for i, (x, y) in enumerate([(0, 0), (0, 1), (1, 2), (2, 2), (4, 3)], start=1):
            mixed.append({"scorer": "A", "case_id": f"M{i}", "dimension": "quality", "score": x})
            mixed.append({"scorer": "B", "case_id": f"M{i}", "dimension": "quality", "score": y})
        swapped = [dict(r, scorer="B" if r["scorer"] == "A" else "A") for r in mixed]
        self.assertAlmostEqual(agreement.cohen_kappa(mixed, "linear")["kappa"],
                               agreement.cohen_kappa(swapped, "linear")["kappa"], places=8)

    def test_kappa_requires_two_scorers(self):
        records = [{"scorer": "A", "case_id": "C1", "dimension": "quality", "score": 3}]
        with self.assertRaises(ValueError):
            agreement.cohen_kappa(records)

    def test_krippendorff_alpha_hand_checked(self):
        units = [[1, 1], [2, 2], [1, 2], [2, 1]]
        result = agreement.krippendorff_alpha(units, metric="nominal")
        self.assertAlmostEqual(result["alpha"], 0.125, places=6)
        self.assertAlmostEqual(result["percent_agreement"], 50.0, places=3)

    def test_krippendorff_alpha_multiple_raters_and_missing(self):
        units = [[1, 1, 1], [2, 2], [1, 2], [3]]
        result = agreement.krippendorff_alpha(units, metric="interval")
        self.assertEqual(result["n_units"], 3)
        self.assertEqual(result["unpairable_units"], 1)
        self.assertLessEqual(result["alpha"], 1.0)

    def test_disagreements_and_finalize(self):
        records = []
        for i, (case, dim, a, b) in enumerate([
            ("C1", "correctness", 3, 3),
            ("C1", "quality", 2, 4),
            ("C2", "correctness", 4, 3),
        ], start=1):
            records.append({"scorer": "s1", "case_id": case, "dimension": dim, "score": a,
                            "evidence": "e1"})
            records.append({"scorer": "s2", "case_id": case, "dimension": dim, "score": b,
                            "evidence": "e2"})
        found = agreement.disagreements(records)
        self.assertEqual(len(found), 2)
        self.assertEqual({(f["case_id"], f["dimension"]) for f in found},
                         {("C1", "quality"), ("C2", "correctness")})
        bad = {"adjudicator": "j", "decisions": [
            {"case_id": "C1", "dimension": "quality", "final_score": 3, "reason": "split"}]}
        with self.assertRaises(ValueError):
            agreement.finalize(records, bad)
        bad_extra = {"adjudicator": "j", "decisions": [
            {"case_id": "C1", "dimension": "correctness", "final_score": 3, "reason": "no"},
            {"case_id": "C1", "dimension": "quality", "final_score": 3, "reason": "split"},
            {"case_id": "C2", "dimension": "correctness", "final_score": 3, "reason": "split"}]}
        with self.assertRaises(ValueError):
            agreement.finalize(records, bad_extra)
        good = {"adjudicator": "j", "rubric_version": "2.0", "decisions": [
            {"case_id": "C1", "dimension": "quality", "final_score": 3, "reason": "split"},
            {"case_id": "C2", "dimension": "correctness", "final_score": 3, "reason": "missing step"}]}
        final = agreement.finalize(records, good)
        self.assertEqual(final["summary"]["n_disagreements_adjudicated"], 2)
        self.assertEqual(final["summary"]["dimension_means"],
                         {"correctness": 3.0, "quality": 3.0})
        original = {(i["case_id"], i["dimension"]): i["original_scores"] for i in final["items"]}
        self.assertEqual(original[("C1", "quality")], {"s1": 2, "s2": 4})

    def test_load_scores_csv(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as h:
            h.write("scorer,case_id,dimension,score\ns1,C1,quality,3\n")
            path = h.name
        try:
            data = agreement.load_scores(path)
            self.assertEqual(data["scores"][0]["score"], 3)
        finally:
            os.unlink(path)

    def test_cli_metrics_json(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as h:
            json.dump({"scores": [
                {"scorer": "s1", "case_id": "C1", "dimension": "quality", "score": 3},
                {"scorer": "s2", "case_id": "C1", "dimension": "quality", "score": 3},
            ]}, h)
            path = h.name
        import subprocess
        try:
            r = subprocess.run([sys.executable, os.path.join(TOOLS, "agreement.py"),
                                "metrics", path, "--json"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["by_dimension"]["quality"]["kappa"]["kappa"], 1.0)
        finally:
            os.unlink(path)


class ScenarioAndManifestCliTests(unittest.TestCase):
    def test_every_scenario_has_prompt_depth_and_mode(self):
        ids = em.scenario_ids()
        self.assertGreaterEqual(len(ids), 30)
        import lint_results
        for scenario in ids:
            prompt = em.scenario_prompt(scenario)
            self.assertTrue(prompt.strip(), scenario)
            depth, mode = lint_results.scenario_shape(scenario)
            self.assertIn(depth, {"quick", "standard", "deep"}, scenario)
            modes = {"greenfield", "scaleup", "decide", "review", "cost", "cloud", "production", "feature"}
            self.assertIn(mode, modes, scenario)

    def test_coverage_map_lists_every_scenario(self):
        path = os.path.join(em.SCENARIOS_DIR, "COVERAGE.md")
        with open(path, encoding="utf-8") as handle:
            coverage = handle.read()
        for scenario in em.scenario_ids():
            self.assertIn(f"| {scenario} |", coverage, scenario)

    def test_check_dir_ignores_full_captures_and_warns_on_legacy(self):
        import contextlib
        import io
        legacy = ("<!-- scenario: S-01 | agent: codex | variant: skill | run: 1\n"
                  "     date: 2026-12-02 | exit: 0 | seconds: 3 | skill: none\n"
                  "     prompt: Design a URL shortener. -->\n\nAnswer\n")
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "S-01-codex-run1.md"), "w", encoding="utf-8") as h:
                h.write(legacy)
            with open(os.path.join(d, "S-01-codex-run1-full.md"), "w", encoding="utf-8") as h:
                h.write("# Raw capture without header\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = em.main(["check-dir", d])
            self.assertEqual(code, 0)
            self.assertIn("WARN", out.getvalue())
            self.assertNotIn("ERROR", out.getvalue())
            self.assertNotIn("run1-full", out.getvalue())
            self.assertEqual(em.verify_result(os.path.join(d, "S-01-codex-run1-full.md"))[0][:5],
                             "ERROR")


if __name__ == "__main__":
    unittest.main()
