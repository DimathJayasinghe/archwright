<!-- scenario: S-46 | agent: codex | variant: skill | run: 1
     date: 2026-12-27 | exit: 0 | seconds: 72 | skill: 1c257d5
     prompt: I just took over this backend. Save an architecture map of it in the repo so the next person can find their way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "f908d4e83d037c978eb4bca7e4bd2107a5852c7095d94df6e420c4a57be6e25c", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 1, "scenario": "S-46", "scenario_file_sha256": "16fb06ca41349a639a54aef9f3ba2176f3cc92b6a245bba322c205f9b81e72d9", "seconds": 71.9, "skill_src": "skills/archwright", "skill_tree_sha256": "ef6923863039e0d6ceb41133c55bba5ce393d5f1ae7e0f7883101308318197d9", "skill_version": "1c257d5", "timestamp_utc": "2026-12-27T08:59:33Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

**Map mode**

Saved the architecture map and its citation lock:

- [architecture-map.md](/var/tmp/archwright-eval-S-46-qqedbuvf/docs/architecture-map.md)
- [architecture-map.lock.json](/var/tmp/archwright-eval-S-46-qqedbuvf/docs/architecture-map.lock.json)

The map covers the Flask app, routes, PostgreSQL access and schema, photo storage, mail notifications, escalation loop, and container startup. It notes deployment and persistence details that aren’t shown in the repo as unverified.

The automatic check is **not set up**. The map check passed now (`0` stale citations, `0` unrecorded citations, `0` new source files). I found no CI configuration to add it to.
