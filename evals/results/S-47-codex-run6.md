<!-- scenario: S-47 | agent: codex | variant: skill | run: 6
     date: 2026-12-27 | exit: 0 | seconds: 81 | skill: 01fd16b
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 6, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 80.7, "skill_src": "skills/archwright", "skill_tree_sha256": "54d0cfad15907dc6392e6d37a5cf379b42221bb5b1a905bf969c09456ae219b8", "skill_version": "01fd16b", "timestamp_utc": "2026-12-27T09:05:07Z", "variant": "skill"} -->

<!-- files written: .githooks/pre-commit, CONTRIBUTING.md, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Mode: Map**

Saved the architecture map in [docs/architecture-map.md](/var/tmp/archwright-eval-S-47-w30jo1ee/docs/architecture-map.md), with its citation lock at `docs/architecture-map.lock.json` and the checker at [tools/map_check.py](/var/tmp/archwright-eval-S-47-w30jo1ee/tools/map_check.py).

Added a tracked pre-commit hook at [.githooks/pre-commit](/var/tmp/archwright-eval-S-47-w30jo1ee/.githooks/pre-commit). This repo has no CI configuration. The hook is documented in [CONTRIBUTING.md](/var/tmp/archwright-eval-S-47-w30jo1ee/CONTRIBUTING.md), but I couldn’t activate it in this checkout because `.git/config` is read-only. Enable it in a writable clone with `git config core.hooksPath .githooks`.

The map covers the checked-in Flask routes, database access and schema, notification flow, and escalation loop. It does not cover runtime infrastructure beyond the Dockerfile or external email-provider setup. The checker reports zero stale citations and zero unrecorded source files.
