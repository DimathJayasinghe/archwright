<!-- scenario: S-48 | agent: codex | variant: skill | run: 6
     date: 2026-12-27 | exit: 0 | seconds: 78 | skill: bd300f8
     prompt: the architecture map is full of STALE marks. bring it up to date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1c603bcbf93b076a811b7c0876a960e4627ade71565fa323ac44f9f79c170094", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 6, "scenario": "S-48", "scenario_file_sha256": "8cd9f40e163f082599b6a5450cae97ad278662f52315f585e3c6d996aedbef22", "seconds": 77.7, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:53:35Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

Updated [docs/architecture-map.md](/var/tmp/archwright-eval-S-48-oimfe6h9/docs/architecture-map.md) and its citation lock. The map now reflects the S3 photo flow, billing API, reference generation, changed webhook and notification behavior, and the fact that app creation no longer starts the escalation loop.

The automatic check passes: **0 stale citations, 0 unchecked citations, 0 new files**.
