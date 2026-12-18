# Improvement report

Date: 2026-12-18. Branch: `improvement/principal-audit`. All changes are uncommitted in the working
tree at the time of writing; the working tree is the deliverable until the branch is committed and
reviewed.

## Cycle summary

| Cycle | Focus | Main changes | Verification |
| - | - | - | - |
| 0 | Baseline | Recorded state from `main` at `eea1bd6` | 117 tests pass; skill validator passes |
| 1 | Deterministic math and lint | Rewrote `score.py` with exact `Decimal` arithmetic, validation, `--normalize`, `--json`, and `--verify`; `lint_output.py` delegated score checks, added `RATE_MATH`, tightened heading matching; fixed `napkin.py` chain SPOF, added `percent`/`convert`/`growth` and `napkin.py check` | 146 tests pass; validator passes; historical lint replayed |
| 2 | Evaluation integrity | Added `tools/eval_manifest.py`, `tools/blind_packets.py`, `tools/agreement.py`; instrumented `run_eval.py` with JSON metadata header; wrote `evals/rubric-v2.md` and `evals/scoring-protocol.md`; added tool tests | 160 tests pass; manifest builds; real result files blind and verify as intended |
| 3 | Coverage and instructions | Added S-23..S-35, `evals/scenarios/COVERAGE.md`, shape metadata reading in `lint_results.py`; updated `SKILL.md`, `estimation.md`, `service-selection.md`, `output-contract.md`, `decisions-playbook.md`, `workflow.md`; expanded `evals/README.md` | 163 tests pass; validator passes; all scenarios parse with valid depth/mode |
| 4 | Documentation and evidence | Added audit report, findings register, architecture map, this report, regression history; appended SUMMARY addendum; updated README, CHANGELOG, coverage map | Final full validation run recorded in `docs/regression-history.md` |

## Key design choices

1. **Exact arithmetic, not rounded floats.** Weighted totals use `decimal.Decimal`. Weights must be
   positive and sum to 10. `--normalize` quantizes scaled weights to six decimals and places the
   residual on the final weight so the sum stays exactly 10, and prints the normalized weights so an
   answer and its verifier use identical numbers. Display rounds half-up to one decimal.
2. **Calculator and answer are linked by verification.** `score.py --verify` recomputes score rows,
   checks descending order in ranked tables, and checks that a "chosen" row is the highest total in
   its role. `napkin.py check` validates displayed calculation outputs against inputs and emits
   PASS/FAIL with formulas. Tolerances are explicit: availability in percentage points (0.05), server
   counts (0.001), and 5 percent relative for other values unless overridden.
3. **Mechanical checks are separated from judgment.** Lint and calculators are deterministic and
   tested, but the scoring protocol and rubric v2 state plainly that a clean lint is not proof of
   correctness, coverage, or operational realism. Rubric v2 scores six dimensions 0-4 and reports hard
   gates (arithmetic/factual, security, user constraint, delivery, inspection) separately.
4. **Evaluation is blind where possible and auditable after.** Blind packet creation strips headers and
   uses opaque case/packet ids with a deterministic seeded shuffle; the mapping lives only in
   `key.json`. Agreement reports weighted Cohen's kappa for two scorers and Krippendorff's alpha for
   any number with missing ratings, plus raw agreement and disagreement lists. `finalize` requires an
   adjudicated score and reason for every disagreement and preserves original scores.
5. **Historical evidence stays untouched.** Legacy result files and summaries are not edited. New result
   headers add a JSON metadata comment alongside the old visible header; verification marks legacy
   headers unverifiable rather than assuming validity. The eval summary gets an appended addendum.

## What is now demonstrably working

- `python3 -m unittest discover -s tools/tests`: 163 tests pass.
- `python3 tools/validate_skill.py skills/archwright`: exit 0.
- `python3 tools/eval_manifest.py build`: writes a manifest for 30 scenarios with skill tree, rubric,
  and scenario/prompt hashes.
- `python3 tools/eval_manifest.py check-dir evals/results`: 61 legacy warnings, 0 errors; raw
  `*-full.md` captures are excluded from run verification.
- `python3 tools/blind_packets.py` on real historical files produces opaque answers with no scenario
  or variant strings in `packet.json`; `key.json` holds the mapping.
- `python3 tools/agreement.py metrics` computes kappa, alpha, raw agreement overall and per dimension;
  `finalize` rejects incomplete or extraneous adjudication.
- `python3 skills/archwright/scripts/score.py --verify evals/results/S-20-opencode-run1-full.md`
  reproduces the 27 wrong-total findings on the historical run.
- `python3 tools/lint_results.py evals/results` replays historical results with scenario shapes read
  from metadata (legacy fallback table preserved), with no new false-positive rate-math findings.

## Honest limitations

- No live agent evaluations were run for this audit. New scenarios S-23..S-35 and the new guidance
  have not been answered by a live agent or scored by two independent readers. Any statement that the
  skill now performs better on live prompts would be unsupported.
- Two-scorer agreement tooling is tested on hand-calculated examples; it has not been exercised with
  real independent scorers. If both scorers are the same model or author, the metric shows rubric
  reproducibility, not independent expert validation.
- `RATE_MATH` catches only explicitly shown divisions. It cannot catch a wrong bare rate written in
  prose with no formula; the S-09 historical defect remains a rubric-scored risk.
- `score.py --verify` recognizes score rows with six 1-5 values and a numeric total. Other table
  layouts must use the structured tools or human review.
- The historical single-reader scores in `evals/results/SUMMARY.md` are unchanged and remain soft
  evidence; the addendum records new tooling and limits rather than retroactively rescoring them.
- Making live reruns reproducible requires access to the agent CLIs and accounts plus two unprimed
  scorers; this was not available and was not fabricated.
