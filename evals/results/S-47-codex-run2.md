<!-- scenario: S-47 | agent: codex | variant: skill | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 111 | skill: 1c257d5
     prompt: I just took over this backend. Save an architecture map of it in the repo, and set it up so the map cannot silently go out of date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "2319f841f43bf866abf5779daff691b9932ff72253164e27fad86f13fe0744d3", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-47", "scenario_file_sha256": "285ae1599dd813083502914c2835ace6b30eef0d64e301706790e242ca781cf5", "seconds": 110.7, "skill_src": "skills/archwright", "skill_tree_sha256": "ef6923863039e0d6ceb41133c55bba5ce393d5f1ae7e0f7883101308318197d9", "skill_version": "1c257d5", "timestamp_utc": "2026-12-27T09:00:12Z", "variant": "skill"} -->

<!-- files written: .github/workflows/architecture-map.yml, docs/architecture-map.lock.json, docs/architecture-map.md, tools/map_check.py -->

**Map mode**

Saved the architecture map in [docs/architecture-map.md](/var/tmp/archwright-eval-S-47-wgt9dmsj/docs/architecture-map.md) and its citation lock in [docs/architecture-map.lock.json](/var/tmp/archwright-eval-S-47-wgt9dmsj/docs/architecture-map.lock.json). The map covers the app, database, work-order flows, attachments, notifications, escalation, and container runtime. It marks production deployment details as unverified.

Added the standalone checker at [tools/map_check.py](/var/tmp/archwright-eval-S-47-wgt9dmsj/tools/map_check.py) and a GitHub Actions check at [.github/workflows/architecture-map.yml](/var/tmp/archwright-eval-S-47-wgt9dmsj/.github/workflows/architecture-map.yml), which checks pushes and pull requests.

The local `.git` directory is read-only, so I couldn’t stage the new files. I generated and checked the initial lock using the checker’s no-Git fallback; it reported zero stale or unchecked citations. Once committed, CI will check the tracked files normally.
