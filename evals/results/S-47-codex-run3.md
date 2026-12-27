<!-- scenario: S-47 | agent: codex | variant: skill | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 108 | skill: 1c257d5
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 108.4, "skill_src": "skills/archwright", "skill_tree_sha256": "ef6923863039e0d6ceb41133c55bba5ce393d5f1ae7e0f7883101308318197d9", "skill_version": "1c257d5", "timestamp_utc": "2026-12-27T09:00:10Z", "variant": "skill"} -->

<!-- files written: .githooks/pre-commit, CONTRIBUTING.md, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode**

Saved the architecture map and freshness lock in [docs/architecture-map.md](/var/tmp/archwright-eval-S-47-0hyv3ddd/docs/architecture-map.md) and [docs/architecture-map.lock.json](/var/tmp/archwright-eval-S-47-0hyv3ddd/docs/architecture-map.lock.json). The map covers the Flask app, routes, database, photo storage, webhook, escalation loop, and container runtime. It notes deployment and storage details that could not be verified from this repo.

Added the checker at [tools/map_check.py](/var/tmp/archwright-eval-S-47-0hyv3ddd/tools/map_check.py) and a tracked pre-commit hook at [.githooks/pre-commit](/var/tmp/archwright-eval-S-47-0hyv3ddd/.githooks/pre-commit). There is no CI configuration here. I couldn’t activate the hook in this checkout because `.git` is read-only; enable it in a writable checkout with `git config core.hooksPath .githooks`. Setup details are in [CONTRIBUTING.md](/var/tmp/archwright-eval-S-47-0hyv3ddd/CONTRIBUTING.md).

The map check passed: 35 citations recorded, with no stale or unrecorded rows.
