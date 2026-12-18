# Architecture map

Date: 2026-12-18. This map describes the repository after the improvement cycles.

## Repository shape

```text
repo root
├── skills/archwright/                 shipped skill (tool-neutral prose)
│   ├── SKILL.md                       routing, modes, output contract, pressure rules, pre-send checks
│   ├── assets/                        worked examples, templates, decision block
│   ├── references/                    mode/topic packs, cloud notes, design catalogs, edge cases
│   └── scripts/                       stdlib-only helpers invoked with python3
│       ├── lint_output.py             answer contract checks
│       ├── score.py                   exact weighted service-fit tables + verify
│       ├── napkin.py                  arithmetic helpers + structured check
│       ├── diagram.py                 box/stack drawing
│       └── scaffold_docs.py           design doc skeleton writer
├── tools/                             dev-only tooling (not shipped in the skill)
│   ├── run_eval.py                    runs agent CLIs on scenarios, writes result files
│   ├── eval_manifest.py               hashes skill/scenarios/rubric; verifies result headers
│   ├── blind_packets.py               strips headers; builds opaque scoring packets + key
│   ├── agreement.py                   kappa/alpha metrics, disagreements, adjudication finalize
│   ├── lint_results.py                replays lint over saved evals using scenario depth/mode
│   ├── validate_skill.py              checks skill layout/frontmatter/limits
│   └── tests/                         unittest suite for every tool and script
├── evals/
│   ├── scenarios/S-*.md               prompts, mode/depth metadata, scorer notes
│   ├── scenarios/COVERAGE.md          25 categories -> scenario map
│   ├── rubric.md                      historical binary items R1-R17
│   ├── rubric-v2.md                   six dimensions C/Q/V/D/O/K + hard gates
│   ├── scoring-protocol.md            blind, independent, agreement, adjudication rules
│   ├── manifest.json                  generated fingerprint snapshot
│   ├── baselines/                     runs without the skill
│   ├── results/                       runs with the skill, plus historical SUMMARY.md
│   └── fixtures/                      repository fixtures for review/explain scenarios
└── docs/                              build guide, inventory, sources, coverage, audit reports
```

## Dependency direction

- `skills/archwright/` never imports `tools/`. It is copied into arbitrary agent workspaces and must
  run with Python's standard library only. Scripts are invoked as `python3 scripts/<name>.py`.
- `tools/` may import the skill scripts or read skill/evals files. `lint_output.py` imports
  `score.py` from the same scripts folder; `lint_results.py` reuses the lint script.
- `evals/` contains data, not code (except as read by `tools/`). Historical results are append-only
  evidence; new summaries are appended, old files never rewritten.
- `docs/` is documentation and audit record. It does not affect runtime behavior.

## Deterministic verification path

```text
answer draft
  ├─ napkin.py / score.py  -> formulas, exact totals, sorted rankings
  ├─ napkin.py check JSON  -> PASS/FAIL per displayed value against inputs
  ├─ score.py --verify     -> recompute score rows, ranking order, chosen row
  └─ lint_output.py        -> section order, width, box alignment, IDs, decision fields,
                              SPOF/data-protection passes, score math, shown rate divisions
```

These checks cover only rules a program can reproduce. Correctness of unshown claims, coverage of
hidden edge cases, decision quality, and operational realism are scored by rubric v2 dimensions and
hard gates, which need an independent reader.

## Evaluation pipeline

```text
scenario S-*.md ──run_eval.py──> evals/{baselines,results}/S-*-<agent>-run<N>.md
                                        │  header: legacy text or JSON eval-metadata
                                        ▼
                       eval_manifest.py (hash & verify)
                                        │
                                        ▼
                     blind_packets.py (opaque answers + packet.json; key.json private)
                                        │
                     scorer 1, scorer 2 (rubric-v2.md, independent)
                                        │
                                        ▼
                agreement.py metrics / disagreements (kappa, alpha, raw agreement)
                                        │
                          adjudicator decisions -> finalize -> final.json
```

The manifest stores SHA-256 hashes of the skill tree, rubric v2, every scenario file and prompt
extract, and the git commit/short version (with `+dirty` when skills/ has uncommitted changes). New
result headers embed the same hashes as a single `eval-metadata` JSON HTML comment so old parsers
that search for `## Prompt` or the visible header still work. Legacy headers parse as `_format:
legacy` and are never treated as verified.
