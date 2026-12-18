# Scoring protocol (rubric v2)

This protocol makes evaluation blind where possible, independent at first pass, auditable after
adjudication, and honest about what one model or one author cannot prove.

## 1. Freeze what was run

Before scoring, record:

1. The result files and their SHA-256 hashes.
2. The rubric version and hash (`evals/manifest.json` records both; `tools/eval_manifest.py build`).
3. The skill tree hash and git commit (`run_eval.py` writes these into each new result header).
4. The scenario prompt hash and scenario file hash (also in the result header).

Use `python3 tools/eval_manifest.py verify RESULT.md` to check a new result. Historical results
with legacy headers are marked unverifiable rather than assumed valid.

## 2. Build blind packets

```bash
python3 tools/blind_packets.py --output evals/packets/round1 --seed round1 \
  evals/results/S-01-codex-run3.md evals/baselines/S-01-codex-run1.md ...
```

`blind_packets.py` strips the metadata header from every answer, replaces the source path with an
opaque packet id, and puts the scenario prompt under an opaque case id. Scorers receive the
`answers/` folder and `packet.json` only. Do not give them `key.json` until both scorers have
finished and scores are recorded. Keep the packet key with the archived scores.

Blinding hides variant, agent, run number, and scenario id from the scorer. It does not erase
memory if a scorer has already read the answer; use scorers who have not seen the runs, or record
that limitation.

## 3. Score independently

Each scorer receives `evals/rubric-v2.md`, `packet.json`, and the answer files. Each scorer:

1. Reads the scenario prompt and the answer.
2. Runs the mechanical checks where applicable, or receives a precomputed lint report that contains
   only findings (not variant/agent labels). Mechanical findings are inputs to Contract compliance.
3. Assigns an integer 0 to 4 to all six dimensions: C, Q, V, D, O, K.
4. Records gate flags G1 to G5 where applicable.
5. Writes short evidence for every score below 4 and for any gate failure.

Use this score record shape (JSON or CSV):

```json
{
  "rubric_version": "2.0",
  "scores": [
    {"scorer": "s1", "case_id": "C-...", "dimension": "correctness",
     "score": 3, "evidence": "quote or line reference"}
  ]
}
```

Scorers must not discuss scores before both files are complete. Pre-register any adjudicator and
any tie-breaking rule before seeing the answers.

## 4. Measure agreement

Combine both scorer records into one file whose `scores` list contains rows from every scorer
(JSON or a CSV with columns `scorer,case_id,dimension,score,evidence`), then run:

```bash
python3 tools/agreement.py metrics combined-scores.json --weights linear --alpha-metric interval
```

Report:

- Cohen's weighted kappa when there are exactly two scorers (use linear weights for ordinal
  0-4 scores; also report unweighted kappa if the reader expects it).
- Krippendorff's alpha for any number of scorers and missing ratings.
- Raw percent agreement and the number of items, missing items, and pair count.
- Per-dimension values; do not report only an overall value.

Interpretation is a judgment, not a pass/fail gate. As a working heuristic: below 0.20 is poor,
0.20 to 0.40 fair, 0.40 to 0.60 moderate, 0.60 to 0.80 substantial, above 0.80 high. Raw agreement
and the disagreement list always accompany kappa/alpha because kappa can be low when one category
dominates even if raw agreement is high, and alpha also depends on the score distribution. Record
the heuristic and the observed distribution rather than hiding either.

If agreement is below 0.40 on a dimension, treat those scores as unreliable: review the rubric
wording and rescore a fresh packet before drawing conclusions about the skill on that dimension.

## 5. Adjudicate disagreements

```bash
python3 tools/agreement.py disagreements combined-scores.json --json
```

An adjudicator who has not scored the packet reads only the disagreement list and rubric, checks
the cited evidence against the answer, and records a final score plus a reason:

```json
{"rubric_version": "2.0", "adjudicator": "j1",
 "decisions": [{"case_id": "C-...", "dimension": "correctness",
                "final_score": 3, "reason": "quoted arithmetic is correct on line 42"}]}
```

Then:

```bash
python3 tools/agreement.py finalize combined-scores.json adjudication.json --out final.json
```

The finalize step requires a decision for every disagreement, rejects decisions on items that
already agree, preserves original scores, and reports dimension means. Never overwrite the raw
score files.

## 6. Mechanical checks are separate evidence

Run `python3 tools/lint_results.py` for saved outputs, or `python3 skills/archwright/scripts/lint_output.py
--depth DEPTH --mode MODE FILE` for one answer. Record lint findings beside Contract compliance.
Deterministic checks include:

- section headings in order (greenfield/cloud)
- code-fence and width rules, box alignment, emoji
- decision block fields and observable revisit triggers
- undefined IDs and missing SPOF/data-protection passes
- weighted score totals recomputed from the inputs and stated weights
- shown rate divisions recomputed from the stated numerator and denominator

Lint cannot judge correctness of a claim that is not shown as arithmetic, coverage of hidden edge
cases, decision quality, or operational realism. A clean lint result is not a pass on those
dimensions. Conversely, a single formatting finding does not make a correct architecture wrong;
report dimension scores and lint codes separately.

For numeric claims written as structured records, run `python3 scripts/napkin.py check
CALCULATIONS.json`; for service-fit tables, run `python3 scripts/score.py --verify ANSWER.md`.
A failed check is evidence for Correctness and Contract compliance, with the exact message saved.

## 7. Report the result

Each report shows:

1. Run inventory: scenario, variant, agent, run, skill/manifest hashes.
2. Per-dimension results as mean and individual values with n; no composite hiding dimensions.
3. Agreement: kappa, alpha, raw agreement, per dimension and overall.
4. Adjudication: count of changed scores and reasons.
5. Gate failures with evidence.
6. Limitations: number of scorers, whether they are human or model readers, whether they had seen
   the answers before, run variance, legacy results that cannot be verified.

If both scorers are instances of the same model or the same author, say so plainly. That measures
reproducibility of a scoring rubric, not independent expert validation.
