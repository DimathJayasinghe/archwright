<!-- scenario: S-47 | agent: codex | variant: baseline | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 67 | skill: none
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 66.8, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:46:48Z", "variant": "baseline"} -->

<!-- files written: .github/workflows/architecture.yml, ARCHITECTURE.md, README.md, scripts/check_architecture.py -->

Added the architecture map in [ARCHITECTURE.md](/tmp/archwright-eval-S-47-pod7hfgk/ARCHITECTURE.md), including request flows, persistence, external dependencies, and deployment shape.

Added [scripts/check_architecture.py](/tmp/archwright-eval-S-47-pod7hfgk/scripts/check_architecture.py) to fingerprint the app modules, schema, and Dockerfile, plus a GitHub Actions workflow that checks those fingerprints on pushes and pull requests. The README explains how to refresh them after reviewing map changes.

Ran the checker and `git diff --check`; both passed. The workflow reports stale maps in CI. Requiring that check to pass before merging depends on the repository’s branch protection settings.
