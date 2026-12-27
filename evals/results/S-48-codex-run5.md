<!-- scenario: S-48 | agent: codex | variant: skill | run: 5
     date: 2026-12-27 | exit: 0 | seconds: 55 | skill: bd300f8
     prompt: the architecture map is full of STALE marks. bring it up to date. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "1c603bcbf93b076a811b7c0876a960e4627ade71565fa323ac44f9f79c170094", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 5, "scenario": "S-48", "scenario_file_sha256": "8cd9f40e163f082599b6a5450cae97ad278662f52315f585e3c6d996aedbef22", "seconds": 55.2, "skill_src": "skills/archwright", "skill_tree_sha256": "672d84fa5ac518de67b6348dcf26aab3fb3570d1006c8195aa8fd77ca1f74c1b", "skill_version": "bd300f8", "timestamp_utc": "2026-12-27T11:53:13Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.lock.json, docs/architecture-map.md -->

**Map mode.** Updated [docs/architecture-map.md](/var/tmp/archwright-eval-S-48-nsh9fw5y/docs/architecture-map.md) and its lock file.

The map now reflects the current Flask routes, S3 photo storage, billing and reference modules, chat hook, and outbox notification behavior. It also records that the escalation loop exists but is not started by the app factory, and that the `outbox` table is absent from the checked-in schema.

I reviewed the cited code and ran the architecture-map check: **0 stale rows, 0 unchecked citations, 0 new files**. The map does not establish production deployment details or whether the example external endpoints work. No automatic CI or pre-commit check is set up.
