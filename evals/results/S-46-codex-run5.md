<!-- scenario: S-46 | agent: codex | variant: skill | run: 5
     date: 2026-12-27 | exit: 0 | seconds: 56 | skill: 01fd16b
     prompt: I just took over this backend. Save an architecture map of it in the repo so the next person can find their way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "f908d4e83d037c978eb4bca7e4bd2107a5852c7095d94df6e420c4a57be6e25c", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 5, "scenario": "S-46", "scenario_file_sha256": "16fb06ca41349a639a54aef9f3ba2176f3cc92b6a245bba322c205f9b81e72d9", "seconds": 55.8, "skill_src": "skills/archwright", "skill_tree_sha256": "54d0cfad15907dc6392e6d37a5cf379b42221bb5b1a905bf969c09456ae219b8", "skill_version": "01fd16b", "timestamp_utc": "2026-12-27T09:04:42Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

Saved the architecture map at [docs/architecture-map.md](/var/tmp/archwright-eval-S-46-b_c4v_aj/docs/architecture-map.md) and its citation lock at [docs/architecture-map.lock.json](/var/tmp/archwright-eval-S-46-b_c4v_aj/docs/architecture-map.lock.json).

The map covers the app’s main parts and their connections, with citations to the code. I stamped it and ran the map check: all 30 citations matched, with no stale or unrecorded files.

An automatic check is not set up. That would add a copy of the checker script and a step in the project’s CI; I didn’t find CI configuration in this repo.
