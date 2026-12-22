# Improvement report

Date: 2026-12-18, updated 2026-12-19. Branch: `improvement/principal-audit`. All changes are
uncommitted in the working tree at the time of writing; the working tree is the deliverable until the
branch is committed and reviewed.

This report covers the initial improvement cycles and the second audit pass that re-checked them. The
second pass found defects in the validators themselves, so its evidence is test and command output,
not a claim that the earlier report was correct.

## Cycle summary

| Cycle | Focus | Main changes | Verification |
| - | - | - | - |
| 0 | Baseline | Recorded state from `main` at `eea1bd6` | 117 tests pass; skill validator passes |
| 1 | Deterministic math and lint | Rewrote `score.py` with exact `Decimal` arithmetic, validation, `--normalize`, `--json`, and `--verify`; `lint_output.py` delegated score checks, added `RATE_MATH`, tightened heading matching; fixed `napkin.py` chain SPOF, added `percent`/`convert`/`growth` and `napkin.py check` | 146 tests pass; validator passes; historical lint replayed |
| 2 | Evaluation integrity | Added `tools/eval_manifest.py`, `tools/blind_packets.py`, `tools/agreement.py`; instrumented `run_eval.py` with JSON metadata header; wrote `evals/rubric-v2.md` and `evals/scoring-protocol.md`; added tool tests | 160 tests pass; manifest builds; real result files blind and verify as intended |
| 3 | Coverage and instructions | Added S-23..S-35, `evals/scenarios/COVERAGE.md`, shape metadata reading in `lint_results.py`; updated `SKILL.md`, `estimation.md`, `service-selection.md`, `output-contract.md`, `decisions-playbook.md`, `workflow.md`; expanded `evals/README.md` | 163 tests pass; validator passes; all scenarios parse with valid depth/mode |
| 4 | Documentation and evidence | Added audit report, findings register, architecture map, this report, regression history; appended SUMMARY addendum; updated README, CHANGELOG, coverage map | 163 tests pass; final validation recorded |
| 5 | Second-pass validator audit | Re-verified every earlier claim; fixed strict manifest provenance and legacy handling, public packet leakage and key placement, agreement score/identity/version validation and kappa scale, napkin arithmetic and structured-record checks, rate-math tolerance, section order, SPOF/RPO detection, and score-table block flushing | 184 tests pass; validator exit 0; strict/legacy manifest runs and S-20 verification reproduced |
| 6 | Second-pass documentation | Corrected stale counts, key paths, legacy semantics, tolerance wording, S-29 arithmetic, and rubric `NA` rule; added second-pass findings and limitations | Full suite and validator re-run; historical files untouched |

## Key design choices

1. **Exact arithmetic, not rounded floats.** Weighted totals use `decimal.Decimal`; weights must be
   positive and sum to 10. `--normalize` quantizes scaled weights to six decimals and places the
   residual on the final weight so the sum stays exactly 10. Display rounds half-up to one decimal.
   Napkin helpers use `Decimal` for ceilings and conversions so an exact ratio such as `0.07 / 0.01`
   does not gain a spurious server from binary float error.
2. **Calculator and answer are linked by verification.** `score.py --verify` recomputes score rows,
   checks descending order in ranked tables, and checks that a "chosen" row is the highest total in
   its role. It flushes a table block at a blank line, heading, separator, or unindented line, so rows
   from separate tables are never compared. `napkin.py check` validates displayed outputs against
   inputs and emits PASS/FAIL with formulas. Tolerances are explicit: availability in percentage
   points (0.05), server counts (0.001), and 5 percent relative for other values unless overridden.
3. **Mechanical checks are separated from judgment.** Lint and calculators are deterministic and
   tested, but the scoring protocol and rubric v2 state plainly that a clean lint is not proof of
   correctness, coverage, or operational realism. Rubric v2 scores six dimensions 0-4 and reports hard
   gates (arithmetic/factual, security, user constraint, delivery, inspection) separately. Every
   rubric-v2 run scores all six dimensions; silence is 0, not `NA`.
4. **Evaluation is blind where possible and auditable after.** Public packets contain only opaque
   packet/case ids, the scenario prompt, an opaque answer path, and instructions; they do not publish
   the seed or answer hashes. The private mapping defaults to `<output>.key.json` outside the packet
   directory. Manifest verification requires the schema, prompt/rubric/scenario/skill hashes, and
   rubric version; legacy headers are errors unless `--allow-legacy` is explicitly requested.
   Agreement requires non-empty scorer/case/dimension identities, integer 0-4 scores, rubric version
   2.0 for JSON, and evidence below 4. Weighted kappa uses the fixed 0-4 scale, not only observed
   categories. `finalize` validates the adjudicator, rubric version, reason, known items, and score
   range.
5. **Historical evidence stays untouched.** Legacy result files and summaries are not edited. New
   result headers add a JSON metadata comment alongside the old visible header. The eval summary gets
   appended addenda, not rewritten history.

## What is now demonstrably working

- `python3 -m unittest discover -s tools/tests -p 'test_*.py'`: 184 tests pass.
- `python3 tools/validate_skill.py skills/archwright`: exit 0.
- `python3 tools/eval_manifest.py build --out /tmp/archwright-audit-manifest.json`: writes a manifest
  for 30 scenarios with skill tree, rubric, and scenario/prompt hashes.
- `python3 tools/eval_manifest.py check-dir evals/results`: exit 1 with 61 legacy ERRORs by default;
  `--allow-legacy` exits 0 with 61 WARNs. Raw `*-full.md` captures are excluded.
- `python3 tools/blind_packets.py` on real historical files produces opaque answers; public
  `packet.json` has no seed or answer hashes; the key is written outside the packet directory.
- `python3 tools/agreement.py metrics` computes kappa, alpha, raw agreement overall and per dimension;
  `finalize` rejects incomplete, out-of-range, or version-mismatched adjudication.
- `python3 skills/archwright/scripts/score.py --verify evals/results/S-20-opencode-run1-full.md`
  reproduces the 27 wrong-total findings on the historical run.
- `python3 tools/lint_results.py evals/results` replays 66 result files (61 run files plus 5 raw
  captures) with scenario shapes read from metadata, preserving the S-20 findings and accepting the
  correctly rounded S-21 rate.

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
- Blind packet ids are deterministic pseudonyms, not encryption. If the seed and candidate set are
  known, the mapping can be reconstructed. Keep the seed and key private and use a fresh seed per
  round.
- The historical single-reader scores in `evals/results/SUMMARY.md` are unchanged and remain soft
  evidence; the addenda record new tooling and limits rather than retroactively rescoring them.
- External URLs were re-checked on 2026-12-22: all 140 returned HTTP 200 after redirects, with content
  spot-checks of the agent-skill vendor docs, the reference course bundle, and the CISA backup PDF.
  Vendor limits, prices, and SLAs remain "verify against vendor docs" claims, not verified facts.
- Making live reruns reproducible requires access to the agent CLIs and accounts plus two unprimed
  scorers; this was not available and was not fabricated.
