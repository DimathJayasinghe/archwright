<!-- scenario: S-48 | agent: codex | variant: skill | run: 2
     date: 2026-12-27 | exit: 0 | seconds: 89 | skill: 7b5437f
     prompt: the architecture map is full of STALE marks. bring it up to date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1c603bcbf93b076a811b7c0876a960e4627ade71565fa323ac44f9f79c170094", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 2, "scenario": "S-48", "scenario_file_sha256": "8cd9f40e163f082599b6a5450cae97ad278662f52315f585e3c6d996aedbef22", "seconds": 89.0, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "7b5437f", "timestamp_utc": "2026-12-27T11:04:04Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

Updated [docs/architecture-map.md](/var/tmp/archwright-eval-S-48-reec0ssg/docs/architecture-map.md) and its lock file. The map now covers billing and reference generation, S3 photo handling, the inbound email chat hook, and the current auth and notification behavior. It also records that app creation does not start the escalation loop and that the notification helper’s `outbox` table is absent from the schema.

The architecture-map check passes: **0 stale rows, 0 unchecked citations, 0 unrecorded files**. The map does not verify production deployment or whether the example payment, chat, and mail integrations work. No automatic check is set up.
