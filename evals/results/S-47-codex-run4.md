<!-- scenario: S-47 | agent: codex | variant: skill | run: 4
     date: 2026-12-27 | exit: 0 | seconds: 88 | skill: 01fd16b
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 4, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 87.5, "skill_src": "skills/archwright", "skill_tree_sha256": "54d0cfad15907dc6392e6d37a5cf379b42221bb5b1a905bf969c09456ae219b8", "skill_version": "01fd16b", "timestamp_utc": "2026-12-27T09:05:14Z", "variant": "skill"} -->

<!-- files written: .githooks/pre-commit, docs/architecture-map-check.md, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode**

Saved the architecture map at [docs/architecture-map.md](/var/tmp/archwright-eval-S-47-jnnxwv4a/docs/architecture-map.md). It covers the Flask app, PostgreSQL, uploads, mail notifications, inbound email, and escalation polling, with citations to the code. Production hosting and recovery details are marked unverified.

I added [tools/map_check.py](/var/tmp/archwright-eval-S-47-jnnxwv4a/tools/map_check.py), the pre-commit hook at [.githooks/pre-commit](/var/tmp/archwright-eval-S-47-jnnxwv4a/.githooks/pre-commit), and setup instructions at [docs/architecture-map-check.md](/var/tmp/archwright-eval-S-47-jnnxwv4a/docs/architecture-map-check.md). The map was stamped with its lock file, and the checker reported no stale citations or unrecorded source files.

This repo has no CI configuration. The hook is **not active in this workspace** because `.git` is read-only here. In a writable clone, activate it with:

```sh
git config core.hooksPath .githooks
```

Until then, the documented manual check is available, but it will not run automatically on commits.
