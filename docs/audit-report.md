# Audit report

Date: 2026-12-18, updated 2026-12-19. Scope: the archwright skill tree (`skills/archwright/`), its
Python tools, the evaluation assets in `evals/`, and repository documentation. Branch:
`improvement/principal-audit`, created from `main` at `eea1bd6`. No historical evaluation outputs were
edited.

This is a second independent pass over the branch. It treated commit `05988b1` and the earlier audit
report as claims to verify, not as trusted conclusions. The pass found real defects in the
deterministic validators that the earlier tests did not catch, fixed them with regression tests, and
recorded what remains unproven.

## Method

1. Read the build brief (`docs/skill-build-guide.md`), knowledge inventory, skill instructions, helper
   scripts, eval harness, rubric, scenarios, historical result summaries, and the original v0.1 core
   plan.
2. Re-ran the baseline test suite and skill validator before changing code.
3. Replayed saved historical results through the lint, score, manifest, and structured-calculation
   checks. Where a check passed, inspected whether the check itself could produce a false pass.
4. Fixed defects in focused cycles: deterministic arithmetic and validation first, then evaluation
   integrity tooling, then scenario/rubric wording and documentation.
5. Re-ran unit tests, skill validation, historical lint, manifest strict/legacy modes, and tool CLIs
   after every cycle. Recorded measured results in `docs/regression-history.md`.

## Baseline state

- Unit tests: 117 passing before changes.
- Skill format validation: `python3 tools/validate_skill.py skills/archwright` passed.
- Historical outputs: preserved as-is, with legacy plain-text headers; five raw `*-full.md` captures
  have no header at all.
- Known eval weakness stated in `evals/results/SUMMARY.md`: one reader scored every run; there was no
  blindness, agreement measurement, or adjudication, and no prompt/rubric hash in result headers.

## Key findings

Detail and per-row verification are in `docs/findings-register.md`.

| ID | Severity | Finding | Outcome |
| - | - | - | - |
| F-01 | Critical | 27 wrong weighted service-fit totals in `S-20-opencode-run1-full.md` | Fixed by exact Decimal scoring and `score.py --verify`; historical row still flagged as evidence |
| F-02 | High | Five S-09 historical files show "12 orders/s" for 100,000/day; correct average is 1.16/s | Added shown-division lint and mandatory arithmetic guidance; bare prose claims remain a reader-scored risk |
| F-03 | High | Single-reader scoring | Added blind packet builder, six-dimension rubric v2, agreement metrics, and adjudication workflow; no live two-scorer run |
| F-04 | High | Results not tied to prompt/rubric/skill versions | Manifest and JSON metadata header for new runs; 61 legacy headers fail strict verification and warn only with `--allow-legacy` |
| F-05 | High | Gaps in 25-category scenario coverage | Added 13 scenarios (S-23 to S-35) and a coverage map; no live runs for them |
| F-06 | Medium | Score tool accepted malformed inputs and used float arithmetic | Strict validation, normalization, exact arithmetic, traceable JSON; second pass fixed table-block flushing |
| F-07 | Medium | Lint false negatives/loose headings | Unified score checks, added rate math and section order, tightened SPOF/RPO detection |
| F-08 | Medium | Napkin chain SPOF error and no structured verification | Fixed chain logic; added percent/convert/growth and `napkin.py check`; second pass fixed arithmetic and schema gaps |
| F-09 | Medium | Skill guidance silent on contradictions and no-new-infrastructure | Added pressure behavior to skill and references, plus S-23/S-24 |
| F-10 | Low | Docs and regression history stale | Added reports and updated user-facing docs; second pass corrected stale counts and semantics |
| F-11 | High | Manifest verification silently accepted missing provenance and ignored `--allow-legacy` | Required all provenance fields; legacy is ERROR by default, WARN only with the flag |
| F-12 | High | Blind packets leaked seed/answer hashes and wrote the key inside the packet directory | Public packet minimized; key defaults outside the output directory; unsafe paths rejected |
| F-13 | Medium | Napkin accepted/rejected wrong arithmetic and record shapes | Restored availability contract, Decimal ceilings, zero conversion, overflow handling, strict schema/unit checks, relative tolerance |
| F-14 | Medium | Lint/score verification false positives and false negatives | Signed/relative rate tolerance, compound-expression handling, section order, SPOF/RPO structure, score block flushing |
| F-15 | Medium | Agreement accepted invalid identities/scores/versions and used observed categories for weighted kappa | Strict 0-4 integer scores, non-empty identities, rubric version/evidence requirements, finalize validation, fixed 0-4 scale |
| F-16 | Low | Scenario, rubric, and documentation wording drifted | Corrected S-29 arithmetic, rubric `NA` rule, counts, key path, legacy semantics, and tolerance wording |

## Evidence commands and measured results

Run from the repository root on 2026-12-19:

```bash
python3 -m unittest discover -s tools/tests -p 'test_*.py'
# Ran 184 tests ... OK

python3 tools/validate_skill.py skills/archwright
# exit 0

python3 tools/eval_manifest.py build --out /tmp/archwright-audit-manifest.json
# wrote /tmp/archwright-audit-manifest.json: 30 scenarios, skill tree 3098936d1f2e, rubric 2.0
# (skill version 05988b1+dirty; the tree hash changes if any skill file changes)

python3 tools/eval_manifest.py check-dir evals/results
# exit 1; 61 ERROR lines, all legacy headers; 0 WARN

python3 tools/eval_manifest.py check-dir evals/results --allow-legacy
# exit 0; 61 WARN lines; 0 ERROR

python3 skills/archwright/scripts/score.py --verify evals/results/S-20-opencode-run1-full.md
# exit 1; 27 SCORE_MATH mismatches

python3 tools/lint_results.py evals/results
# 66 result files (61 run files + 5 raw captures); 19 clean;
# S-20-opencode-run1-full.md: 28 findings (SCORE_MATH x27, NO_SPOF_PASS x1);
# S-21-claude-run1.md: 9 findings (DECISION_BECAUSE x2, WIDTH x7), no RATE_MATH
```

`eval_manifest.py verify evals/results/S-20-opencode-run1-full.md` returns an error because that file
is a raw capture with no header; `--allow-legacy` only changes the handling of legacy headers, not
missing ones. This is why `check-dir` excludes `*-full.md`.

## Facts, assumptions, and unverified claims

**Verified facts (reproducible with the commands above):**

- The unit suite has 184 tests and passes.
- The skill tree passes `validate_skill.py`.
- The manifest builds for all 30 scenarios and records skill, rubric, scenario, and prompt hashes.
- Strict `check-dir` fails on 61 legacy run headers; `--allow-legacy` downgrades them to warnings.
- `score.py --verify` finds 27 wrong totals in the historical S-20 run.
- Historical lint output is unchanged on the known files and no longer reports a false `RATE_MATH`
  on S-21's correctly rounded `0.03`.
- The new regression tests exercise the specific defects listed in F-11 to F-16, including missing
  provenance fields, packet leakage, invalid agreement records, Decimal ceiling cases, unit
  mismatches, tolerance floors, section order, SPOF/RPO negation, and cross-table score rows.

**Assumptions (stated, not proven):**

- The historical S-20 totals were intended as weighted sums of the six displayed scores and the
  stated weights. The script's interpretation matches the documented table format.
- The six rubric dimensions and the 0-4 anchors are a reasonable evaluation design; the audit does not
  validate them against external expert consensus.
- The corrected S-29 scorer note interprets the 10x burst as a rate multiplier and the daily volume as
  unchanged unless the burst lasts a full day.
- Availability targets below 100% are meaningful; 100% is rejected because it has no finite downtime
  budget and was excluded by the original contract.

**Unverified claims (not established by this audit):**

- No live agent runs were executed. There is no evidence that S-23..S-35 or the new pressure guidance
  improve live answer quality.
- No independent two-scorer evaluation exists. Kappa and alpha are tested on fixtures, not on real
  unprimed scorers.
- External URLs were re-checked on 2026-12-22: all 140 returned HTTP 200 after redirects, with content
  spot-checks of the agent-skill vendor docs, the reference course bundle, and the CISA backup PDF.
  Vendor limits, prices, and SLAs were not re-verified in detail; vendor-specific statements in skill
  references remain "verify against vendor docs". ISO/IEC 25010 is still an unverified link cited by
  name.
- Blind packet ids are deterministic pseudonyms. They hide accidental identity, not a determined
  reconstruction with the seed and candidate set.
- Lint and calculators cannot judge semantic correctness, missing edge cases, or operational realism.

## What this audit does not prove

- It does not prove that live answer quality improved. The proof covers deterministic tooling,
  repository integrity, scenario/instruction design, and the honesty of the recorded limitations.
- Historical results remain the only agent evidence, produced under the earlier single-reader process
  and earlier skill versions.
- Agreement tooling is tested with hand-checked examples, not validated on real multi-scorer packets.
- A clean lint result is not a pass on correctness, coverage, decision quality, or operational
  completeness; rubric v2 and an independent reader are still required.
