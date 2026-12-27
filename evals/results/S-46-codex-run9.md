<!-- scenario: S-46 | agent: codex | variant: skill | run: 9
     date: 2026-12-27 | exit: 0 | seconds: 52 | skill: 01fd16b+dirty
     prompt: I just took over this backend. Save an architecture map of it in the repo so the next person can find their way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "f908d4e83d037c978eb4bca7e4bd2107a5852c7095d94df6e420c4a57be6e25c", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 9, "scenario": "S-46", "scenario_file_sha256": "16fb06ca41349a639a54aef9f3ba2176f3cc92b6a245bba322c205f9b81e72d9", "seconds": 52.3, "skill_src": "skills/archwright", "skill_tree_sha256": "f9645cb3bb76afed2f3b38fe87d7b90cd6821b1b5241afdeaafb92c8ed11dc23", "skill_version": "01fd16b+dirty", "timestamp_utc": "2026-12-27T09:08:09Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

**Map mode.** Saved the architecture map in [docs/architecture-map.md](/var/tmp/archwright-eval-S-46-ede2jqnc/docs/architecture-map.md) and its citation lock in [docs/architecture-map.lock.json](/var/tmp/archwright-eval-S-46-ede2jqnc/docs/architecture-map.lock.json). The map covers the app’s parts and connections; production hosting and persistent storage details remain unverified.

The automatic check passed: 0 stale citations and 0 unrecorded source files. No CI configuration was present in the tracked files I inspected.

Without an automatic check, this map will go out of date and nothing will say so. Do you want me to add one: a copy of the check script in `tools`, and a pre-commit hook?
