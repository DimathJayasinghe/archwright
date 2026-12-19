# Regression history

Date: 2026-12-18, updated 2026-12-19. Branch: `improvement/principal-audit` from `eea1bd6`. Each row
records a measured checkpoint, not a projected one. Commands are run from the repository root. Test
counts come from `python3 -m unittest discover -s tools/tests -p 'test_*.py'`.

| Checkpoint | Tests | Skill validator | Historical lint (`tools/lint_results.py evals/results`) | Key tool checks |
| - | - | - | - | - |
| Baseline (`main` at `eea1bd6`) | 117 OK | exit 0 | 28 findings on `S-20-opencode-run1-full.md` including `SCORE_MATH x27`; other historical counts matched docs | old scripts only |
| Cycle 1: math/lint/napkin hardening | 146 OK | exit 0 | No new false positives; `S-20-opencode-run1-full.md` still 28 findings (`SCORE_MATH x27`) | `score.py --verify` reports 27 wrong totals; `napkin.py check` PASS/FAIL verified |
| Cycle 2: eval tooling | 160 OK | exit 0 | Unchanged | `eval_manifest.py build` wrote manifest for 30 scenarios; `blind_packets.py` and `agreement.py` CLI checked on real/temp data |
| Cycle 3: scenarios and skill instruction updates | 163 OK | exit 0 | Unchanged | All 30 scenarios parse prompts and have valid depth/mode; coverage map lists every scenario |
| Cycle 4: docs and final validation | 163 OK | exit 0 | Unchanged (65 result files including raw full captures; `S-20-opencode-run1-full.md` 28 findings) | `check-dir evals/results`: 61 legacy WARN, 0 ERROR under the earlier permissive behavior; `eval_manifest.py build` deterministic |
| Cycle 5: second-pass validator audit | 184 OK | exit 0 | 66 result files (61 run files + 5 raw captures), 19 clean; `S-20-opencode-run1-full.md` 28 findings (`SCORE_MATH x27`, `NO_SPOF_PASS x1`); `S-21-claude-run1.md` 9 findings (`DECISION_BECAUSE x2`, `WIDTH x7`) and no `RATE_MATH` | `score.py --verify` S-20: 27 mismatches; manifest strict: 61 ERROR exit 1; `--allow-legacy`: 61 WARN exit 0; packet key written outside output |
| Cycle 6: second-pass docs | 184 OK | exit 0 | Unchanged from cycle 5 | Re-ran full suite, validator, manifest modes, S-20 verification; historical files untouched |

## Historical lint detail

`tools/lint_results.py` replays 66 saved result files: 61 run files and 5 raw `*-full.md` captures.
The raw captures have no eval metadata header and are excluded from `eval_manifest.py check-dir`.

Known findings are preserved. `S-20-opencode-run1-full.md` has 28 findings: 27 true `SCORE_MATH`
findings from wrong weighted totals and one `NO_SPOF_PASS` finding. `S-21-claude-run1.md` has 9
findings (`DECISION_BECAUSE x2`, `WIDTH x7`); its `100 / 3,600 = 0.03` line is a legitimate rounding
and is no longer reported as `RATE_MATH`.

Historic summaries and result files were not modified. `evals/results/SUMMARY.md` received appended
addenda dated 2026-12-18 and 2026-12-19.

## Second-pass regression coverage added

- `tools/tests/test_score.py`: separate-table block flushing, negated "chosen" text, exponent weights,
  negative-weight rejection, and the existing exact-total/ranking/pipe-row coverage.
- `tools/tests/test_napkin.py`: availability 100 and 0 rejection, exact-decimal server ceilings,
  `convert_time(0)`, growth overflow, chain near-100 rejection, malformed-record extras, unit/dimension
  mismatch, tiny wrong rates, and fixed tolerance boundaries.
- `tools/tests/test_lint_output.py`: rounded-display rate acceptance, tiny wrong rate rejection,
  compound additive expressions, negative divisions, section order, and SPOF/RPO negation and
  targetless mentions.
- `tools/tests/test_eval_tools.py`: required provenance fields, schema/rubric/scenario/skill
  provenance, baseline versus skill tree rules, strict versus `--allow-legacy` `check-dir`, public
  packet minimization, key placement/refusal, non-empty identities, 0-4 score range, evidence and
  rubric version requirements, sparse-category weighted kappa, alpha, finalize validation, and CLI
  finalize audit output.

## Re-run commands

```bash
python3 -m unittest discover -s tools/tests -p 'test_*.py'
python3 tools/validate_skill.py skills/archwright
python3 tools/lint_results.py evals/results
python3 tools/eval_manifest.py check-dir evals/results
python3 tools/eval_manifest.py check-dir evals/results --allow-legacy
python3 skills/archwright/scripts/score.py --verify evals/results/S-20-opencode-run1-full.md
```
