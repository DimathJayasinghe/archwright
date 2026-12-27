<!-- scenario: S-47 | agent: codex | variant: baseline | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 66 | skill: none
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 66.1, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:46:47Z", "variant": "baseline"} -->

<!-- files written: .github/workflows/architecture.yml, docs/architecture.md, scripts/check_architecture.py -->

Added [docs/architecture.md](/tmp/archwright-eval-S-47-j00b5_jg/docs/architecture.md), covering the runtime, modules, request flows, data model, and operational boundaries.

Added [scripts/check_architecture.py](/tmp/archwright-eval-S-47-j00b5_jg/scripts/check_architecture.py) to fingerprint the app modules, schema, and Dockerfile. The GitHub Actions workflow at [.github/workflows/architecture.yml](/tmp/archwright-eval-S-47-j00b5_jg/.github/workflows/architecture.yml) fails when that fingerprint is stale. After reviewing a backend change, refresh it with:

```sh
python scripts/check_architecture.py --update
```

The checker passed for all 11 backend files, and `git diff --check` was clean.
