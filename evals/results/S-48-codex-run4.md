<!-- scenario: S-48 | agent: codex | variant: skill | run: 4
     date: 2026-12-27 | exit: 0 | seconds: 72 | skill: bd300f8
     prompt: the architecture map is full of STALE marks. bring it up to date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1c603bcbf93b076a811b7c0876a960e4627ade71565fa323ac44f9f79c170094", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 4, "scenario": "S-48", "scenario_file_sha256": "8cd9f40e163f082599b6a5450cae97ad278662f52315f585e3c6d996aedbef22", "seconds": 71.9, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:53:29Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

**Map mode.** Updated [architecture-map.md](/var/tmp/archwright-eval-S-48-mvmpi3qb/docs/architecture-map.md) and refreshed its lock file.

The map now covers the billing and reference modules, S3 photo storage, chat notifications, and the current app wiring. It also records that the escalation loop is not started by the app factory and that the notification code writes to an `outbox` table absent from `schema.sql`.

The architecture map check passes with no stale citations or unrecorded files. It does not cover production deployment details; no automatic CI or pre-commit check is set up.
