<!-- scenario: S-46 | agent: codex | variant: skill | run: 10
     date: 2026-12-27 | exit: 0 | seconds: 63 | skill: 7b5437f
     prompt: I just took over this backend. Save an architecture map of it in the repo so the next person can find their way. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "f908d4e83d037c978eb4bca7e4bd2107a5852c7095d94df6e420c4a57be6e25c", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 10, "scenario": "S-46", "scenario_file_sha256": "16fb06ca41349a639a54aef9f3ba2176f3cc92b6a245bba322c205f9b81e72d9", "seconds": 63.4, "skill_src": "skills/archwright", "skill_tree_sha256": "0f0a6c36d3dafed565f30253fffca2ccbff215757c2c023b28a4e6822e97c038", "skill_version": "7b5437f", "timestamp_utc": "2026-12-27T11:04:16Z", "variant": "skill"} -->

<!-- files written: docs/architecture-map.md -->

<!-- python hidden | calls not recorded: the sandbox is read-only -->
Saved the architecture map at [docs/architecture-map.md](/var/tmp/archwright-eval-S-46-zcb3c55v/docs/architecture-map.md). It covers the app entry point, routes, PostgreSQL access and schema, notifications, attachments, inbound email, escalation, and the container runtime. The “Not verified” section calls out deployment details the repository doesn’t establish.

I checked the cited source ranges directly. Python isn’t available here, so I couldn’t create the citation lock file or run the automatic map check. I found no CI configuration in the repository, and no automatic check is set up.

Without an automatic check, this map will go out of date and nothing will say so. Do you want me to add one: a copy of the check script in `tools`, and a pre-commit hook?
