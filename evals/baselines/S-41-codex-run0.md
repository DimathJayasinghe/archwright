<!-- scenario: S-41 | agent: codex | variant: baseline | run: 0
     date: 2026-12-27 | exit: 0 | seconds: 43 | skill: none
     prompt: docs/architecture-map.md describes part of this backend. Is it still correct? List everything that no longer matches the code, with the file and line. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-27", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ef75b68f2d4c12c655b3e50c69cec15ea5074a97da1107f7db06a38bb464750f", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 0, "scenario": "S-41", "scenario_file_sha256": "f2fb6fb7d7cd3a470eba077f8f91be8ac8105fde4ded4729b364ad91c1124dc1", "seconds": 43.2, "skill_src": "skills/archwright", "skill_tree_sha256": "", "skill_version": "none", "timestamp_utc": "2026-12-27T08:31:14Z", "variant": "baseline"} -->

The map is mostly current. I found one mismatch:

- **The alert sender’s polling interval is described as fixed at two seconds** in [docs/architecture-map.md](/tmp/archwright-eval-S-41-49xlr8h3/docs/architecture-map.md:51). In [sendalerts.py](/tmp/archwright-eval-S-41-49xlr8h3/hc/api/management/commands/sendalerts.py:201), it checks for overdue checks and unprocessed flips in a loop, then sleeps for two seconds only when idle ([lines 210–213](/tmp/archwright-eval-S-41-49xlr8h3/hc/api/management/commands/sendalerts.py:210)). Under load, it can loop more frequently.

I found no other statements that no longer match the code.
