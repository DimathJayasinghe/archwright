# Audit report

Date: 2026-12-18. Scope: the archwright skill tree (`skills/archwright/`), its Python tools, the
evaluation assets in `evals/`, and repository documentation. Branch: `improvement/principal-audit`,
created from `main` at `eea1bd6`. No historical evaluation outputs were edited.

## Method

1. Read the build brief (`docs/skill-build-guide.md`), knowledge inventory, skill instructions, helper
   scripts, eval harness, rubric, scenarios, and historical result summaries.
2. Re-ran the baseline test suite and skill validator before changing code.
3. Replayed saved historical results through the lint and calculator checks to measure real defects
   rather than relying on the summaries alone.
4. Fixed defects in focused cycles: deterministic arithmetic and validation first, then evaluation
   integrity tooling, then scenario coverage and skill guidance, then documentation.
5. Re-ran unit tests, skill validation, historical lint, and tool CLIs after every cycle; recorded
   results in `docs/regression-history.md`.

## Baseline state

- Unit tests: 117 passing before changes.
- Skill format validation: `python3 tools/validate_skill.py skills/archwright` passed.
- Historical outputs: preserved as-is, with legacy plain-text headers.
- Known eval weakness stated in `evals/results/SUMMARY.md`: one reader scored every run; there was no
  blindness, agreement measurement, or adjudication, and no prompt/rubric hash in result headers.

## Key findings (detail in `docs/findings-register.md`)

| ID | Severity | Finding | Outcome |
| - | - | - | - |
| F-01 | Critical | 27 wrong weighted service-fit totals in `S-20-opencode-run1-full.md` | Fixed by exact Decimal scoring and `score.py --verify`; historical row still flagged as evidence |
| F-02 | High | Five S-09 historical files show "12 orders/s" for 100,000/day; correct average is 1.16/s | Added shown-division lint and mandatory arithmetic guidance; bare prose claims remain a reader-scored risk |
| F-03 | High | Single-reader scoring | Added blind packet builder, six-dimension rubric v2, agreement metrics, and adjudication workflow |
| F-04 | High | Results not tied to prompt/rubric/skill versions | Manifest and JSON metadata header for new runs; 61 legacy headers flagged unverifiable |
| F-05 | High | Gaps in 25-category scenario coverage | Added 13 scenarios (S-23 to S-35) and a coverage map |
| F-06 | Medium | Score tool accepted malformed inputs and used float arithmetic | Strict validation, normalization, exact arithmetic, traceable JSON |
| F-07 | Medium | Lint false negatives/loose headings | Unified score checks, added rate math, stricter heading-line matching |
| F-08 | Medium | Napkin chain SPOF error and no structured verification | Fixed chain logic; added percent/convert/growth and `napkin.py check` |
| F-09 | Medium | Skill guidance silent on contradictions and no-new-infrastructure | Added pressure behavior to skill and references, plus S-23/S-24 |
| F-10 | Low | Docs and regression history stale | Added reports and updated user-facing docs |

## Evidence commands run

```bash
python3 -m unittest discover -s tools/tests
python3 tools/validate_skill.py skills/archwright
python3 tools/lint_results.py evals/results
python3 skills/archwright/scripts/score.py --verify evals/results/S-20-opencode-run1-full.md
python3 tools/eval_manifest.py build
python3 tools/eval_manifest.py check-dir evals/results
```

The first command ran 163 tests after all changes (see `docs/regression-history.md` for the per-cycle
counts). The verifier returned 27 `SCORE_MATH` lines on the historical S-20 run 1 file, matching the
defects found by reading it. `check-dir` reported 61 legacy headers as warnings and no errors once raw
`*-full.md` captures (which are not harness runs) were excluded.

## What this audit does not prove

- No new live agent runs were executed. There is no new evidence that live answer quality improved;
  the proof here covers deterministic tooling, repository integrity, and scenario/instruction design.
- Historical results remain the only agent evidence, produced under the earlier single-reader process
  and earlier skill versions.
- Agreement tooling is tested with hand-checked examples, not validated on real multi-scorer packets.
