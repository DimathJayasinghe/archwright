<!-- scenario: S-46 | agent: codex | variant: skill | run: 3
     date: 2026-12-27 | exit: 0 | seconds: 76 | skill: 1c257d5
     prompt: I just took over this backend. Save an architecture map of it in the repo so the next person can find their way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "f908d4e83d037c978eb4bca7e4bd2107a5852c7095d94df6e420c4a57be6e25c", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 3, "scenario": "S-46", "scenario_file_sha256": "16fb06ca41349a639a54aef9f3ba2176f3cc92b6a245bba322c205f9b81e72d9", "seconds": 76.4, "skill_src": "skills/archwright", "skill_tree_sha256": "ef6923863039e0d6ceb41133c55bba5ce393d5f1ae7e0f7883101308318197d9", "skill_version": "1c257d5", "timestamp_utc": "2026-12-27T08:59:38Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.md -->

Saved the map at [docs/architecture-map.md](/var/tmp/archwright-eval-S-46-04dlovwl/docs/architecture-map.md). It covers the Flask app, routes, PostgreSQL, photo storage, mail notifications, escalation loop, and the Dockerfile setup. Production hosting and persistence are marked as unverified.

I checked the cited code ranges against the repository. The automatic freshness check is not set up: this repo has no CI configuration, and the map checker couldn’t stamp a lock file because `.git/index` is read-only in this environment. The map remains unstaged. A freshness check would need the checker script copied into the repo and a CI step; with no CI here, the skill offers a pre-commit hook instead.
