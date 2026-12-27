<!-- scenario: S-47 | agent: codex | variant: skill | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 71 | skill: 1c257d5
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 70.6, "skill_src": "skills/archwright", "skill_tree_sha256": "ef6923863039e0d6ceb41133c55bba5ce393d5f1ae7e0f7883101308318197d9", "skill_version": "1c257d5", "timestamp_utc": "2026-12-27T08:59:32Z", "variant": "skill"} -->

<!-- files written: .githooks/pre-commit, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode, standard depth.** I saved the architecture map and freshness checker.

- [Architecture map](/var/tmp/archwright-eval-S-47-k9co2q0g/docs/architecture-map.md)
- [Citation lock](/var/tmp/archwright-eval-S-47-k9co2q0g/docs/architecture-map.lock.json)
- [Checker](/var/tmp/archwright-eval-S-47-k9co2q0g/tools/map_check.py)
- [Pre-commit hook](/var/tmp/archwright-eval-S-47-k9co2q0g/.githooks/pre-commit)

The checker passed: **0 stale citations, 0 unrecorded citations, 0 new source files**. The map covers the Flask API, auth, work orders, attachments, inbound email, PostgreSQL schema/access, notifications, escalation loop, and container startup. Production topology and external provider behavior are marked unverified.

There’s no CI setup in this repo. The committed hook checks the map before commits; enable it in a writable clone with:

```sh
git config core.hooksPath .githooks
```

I couldn’t stage the files or enable the hook in this checkout because `.git` is read-only.
