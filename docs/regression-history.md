# Regression history

Date: 2026-12-18. Branch: `improvement/principal-audit` from `eea1bd6`. Each row records a measured
checkpoint, not a projected one. Commands are run from the repository root. Test counts come from
`python3 -m unittest discover -s tools/tests`.

| Checkpoint | Tests | Skill validator | Historical lint (`tools/lint_results.py evals/results`) | Key tool checks |
| - | - | - | - | - |
| Baseline (`main` at `eea1bd6`) | 117 OK | exit 0 | 28 findings on `S-20-opencode-run1-full.md` including `SCORE_MATH x27`; other historical counts matched docs | old scripts only |
| Cycle 1: math/lint/napkin hardening | 146 OK | exit 0 | No new false positives; `S-20-opencode-run1-full.md` still 28 findings (`SCORE_MATH x27`) | `score.py --verify` reports 27 wrong totals; `napkin.py check` PASS/FAIL verified |
| Cycle 2: eval tooling | 160 OK | exit 0 | Unchanged | `eval_manifest.py build` wrote manifest for 30 scenarios; `blind_packets.py` and `agreement.py` CLI checked on real/temp data |
| Cycle 3: scenarios and skill instruction updates | 163 OK | exit 0 | Unchanged | All 30 scenarios parse prompts and have valid depth/mode; coverage map lists every scenario |
| Cycle 4: docs and final validation | 163 OK | exit 0 | Unchanged (65 result files including raw full captures; `S-20-opencode-run1-full.md` 28 findings) | `check-dir evals/results`: 61 legacy WARN, 0 ERROR; `eval_manifest.py build` deterministic |

## Historical lint detail

`tools/lint_results.py` output before and after this work agrees on known findings. The new
`RATE_MATH` check produced no findings on historical result files (its tests use explicit failing
and passing divisions). The 27 `SCORE_MATH` findings on `evals/results/S-20-opencode-run1-full.md`
are true positives: that saved output's weighted service-fit totals do not equal the sums of its
stated scores and weights.

Historic summaries and result files were not modified. `evals/results/SUMMARY.md` received an
appended addendum dated 2026-12-18.

## Regression coverage added

- `tools/tests/test_score.py`: exact totals, rounding half-up, weight validation and normalization,
  duplicate/empty candidate names, malformed rows, pipe rows, tie ordering, JSON traceability,
  verification of wrong totals, rankings, chosen rows, and weights.
- `tools/tests/test_napkin.py`: invalid/non-finite inputs, zero denominators, chain SPOF behavior,
  percent/convert/growth, structured check PASS/FAIL and tolerance behavior.
- `tools/tests/test_lint_output.py`: rate math, score delegation, heading-line strictness, mode/depth
  shapes.
- `tools/tests/test_eval_tools.py`: manifest hashes, new/legacy result headers, stale prompt hash
  detection, blind packet stripping/determinism/no leakage, kappa and alpha against hand-checked
  values, disagreement listing, adjudication completeness, scenario metadata, coverage map, and
  `check-dir` behavior.

## Re-run commands

```bash
python3 -m unittest discover -s tools/tests
python3 tools/validate_skill.py skills/archwright
python3 tools/lint_results.py evals/results
python3 tools/eval_manifest.py check-dir evals/results
```
