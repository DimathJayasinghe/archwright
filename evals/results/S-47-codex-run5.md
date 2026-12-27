<!-- scenario: S-47 | agent: codex | variant: skill | run: 5
     date: 2026-12-27 | exit: 0 | seconds: 96 | skill: 01fd16b
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 5, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 95.7, "skill_src": "skills/archwright", "skill_tree_sha256": "54d0cfad15907dc6392e6d37a5cf379b42221bb5b1a905bf969c09456ae219b8", "skill_version": "01fd16b", "timestamp_utc": "2026-12-27T09:05:22Z", "variant": "skill"} -->

<!-- files written: .githooks/pre-commit, docs/architecture-map-check.md, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode:** I added the architecture map at [docs/architecture-map.md](/var/tmp/archwright-eval-S-47-66m2yc56/docs/architecture-map.md) and the checker’s recorded hashes at [docs/architecture-map.lock.json](/var/tmp/archwright-eval-S-47-66m2yc56/docs/architecture-map.lock.json). The map covers the app, database access and schema, routes, notifications, escalation loop, and container runtime. It notes deployment and operational details that the repository does not verify.

The checker is [tools/map_check.py](/var/tmp/archwright-eval-S-47-66m2yc56/tools/map_check.py). I added a pre-commit hook at [.githooks/pre-commit](/var/tmp/archwright-eval-S-47-66m2yc56/.githooks/pre-commit) and setup instructions at [docs/architecture-map-check.md](/var/tmp/archwright-eval-S-47-66m2yc56/docs/architecture-map-check.md).

The map check passed: **0 stale citations, 0 unrecorded citations, 0 new source files**. There’s no CI configuration in this repo. The hook is included but not active in this checkout because `.git` is read-only here. Activate it with:

```sh
git config core.hooksPath .githooks
```
