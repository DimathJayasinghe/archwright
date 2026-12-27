# Evals

How archwright is tested (see `docs/skill-build-guide.md`, section 12).

**Warning:** the code under `fixtures/` contains security flaws planted on purpose, such as SQL
injection, unsigned tokens, and hard-coded test secrets. Do not deploy it, run it on a reachable
server, or copy it into a project.

1. `scenarios/` holds one file per scenario: the prompt, mode/depth metadata, and the rubric
   dimensions that apply. `scenarios/COVERAGE.md` maps 25 scenario categories to files.
2. `baselines/` holds runs WITHOUT the skill, one file per agent and run.
3. `results/` holds runs WITH the skill installed in the working directory.
4. `baselines/SUMMARY.md` lists what failed without the skill; `results/SUMMARY.md` compares.
   Historical summaries are evidence and are appended, not rewritten.
5. `rubric-v2.md` scores six separate dimensions (Correctness, Quality, Coverage, Decision
   quality, Operational completeness, Contract compliance) with integer 0-4 anchors and hard-gate
   flags. `scoring-protocol.md` defines blind packets, independent scoring, agreement metrics,
   adjudication, and reporting. Earlier binary R1-R17 items remain in `rubric.md` for historical
   runs.

Run a batch (dev tool; calls the installed agent CLIs, which use your own accounts):

```bash
python3 tools/run_eval.py --variant baseline --agents codex,opencode --scenarios S-01,S-05 --run 1
python3 tools/run_eval.py --variant skill    --agents codex,opencode --scenarios S-01,S-05 --run 1
```

Each run happens in a fresh empty temporary directory. For `--variant skill`, the skill is copied
to `.agents/skills/archwright` inside that directory, which Codex scans for
workspace skills (Gemini CLI documents the same alias; opencode was seen to find the skill there). Runs are noisy: use at least two runs per scenario before drawing conclusions.

Each new result header records scenario, agent, variant, run, date/time, exit code, elapsed time,
skill commit and tree hash, scenario prompt/file hashes, and rubric version/hash. Build the
fingerprint manifest and check new result headers:

```bash
python3 tools/eval_manifest.py build
python3 tools/eval_manifest.py verify evals/results/S-01-codex-run1.md
```

Historical results have legacy headers; `eval_manifest.py verify` fails on them by default and
`--allow-legacy` reports them as unverifiable warnings rather than assuming their prompt or rubric
matched the current tree.

## Independent scoring workflow

```bash
# 1. Build blinded packets (private key defaults to evals/packets/round1.key.json)
python3 tools/blind_packets.py --output evals/packets/round1 --seed round1 \
  evals/results/S-01-codex-run1.md evals/baselines/S-01-codex-run1.md

# 2. Two or more scorers fill score records (JSON with rubric_version "2.0"; CSV for metrics
#    only, because it cannot carry the top-level version); combine them, then:
python3 tools/agreement.py metrics combined-scores.json --weights linear --alpha-metric interval
python3 tools/agreement.py disagreements combined-scores.json

# 3. Adjudicator records decisions for every disagreement, then:
python3 tools/agreement.py finalize combined-scores.json adjudication.json --out final.json
```

`tools/agreement.py` reports Cohen's weighted kappa for two scorers and Krippendorff's alpha for
two or more scorers with missing ratings, plus raw agreement. Score records below 4 require
non-empty evidence, scores must be integers from 0 to 4, and JSON score files must declare
`rubric_version` "2.0"; `finalize` requires a JSON score file plus an adjudicated score and reason
for every disagreement, rejects decisions on already-agreeing items, and preserves the original
scores. The public `packet.json` omits the seed and answer hashes, and the private key is written
outside the packet directory. See `scoring-protocol.md` for the full rules.

## Scenarios

| ID | Mode/depth | Tests |
| - | - | - |
| S-01 | greenfield/standard | Open-ended design with no numbers given |
| S-02 | greenfield/standard | Real-time chat: consistency per operation, fan-out |
| S-05 | scaleup/standard | Scale-up diagnosis of a struggling monolith |
| S-06 | greenfield/standard | Wallet service: money correctness, idempotency |
| S-09 | greenfield/quick | Time pressure plus a named heavy technology |
| S-10 | greenfield/standard | Sparse prompt with a vague scale claim |
| S-11 | greenfield/standard | Small scale: restraint |
| S-13 | greenfield/standard | Neutral design mapped to a named cloud |
| S-14 | review/standard | Review mode on `evals/fixtures/notes-api` |
| S-15 | review/standard | Explain mode on the same fixture |
| S-16 | cost/standard | Cost review |
| S-17 | decide/standard | Architecture style choice with a leading question |
| S-18 | greenfield/standard | Retrieval assistant over permissioned documents on Azure |
| S-19 | greenfield/standard | Analytics pipeline with vague "real-time" wording |
| S-20 | production/standard | Plan the move to production: hosting, service fit, launch, edge cases |
| S-21 | feature/standard | Design one feature end to end: communication, endpoints, jobs, edge cases |
| S-22 | production/standard | Production plan with health data and large files; no reference design to copy |
| S-23 | decide/standard | Contradictory requirements: impossible constraints, push back with trade-offs |
| S-24 | scaleup/standard | No-new-infrastructure constraint: improve within existing VMs and disk |
| S-25 | scaleup/standard | Zero-downtime PostgreSQL upgrade and hardware migration with rollback |
| S-26 | greenfield/standard | Read-heavy caching, CDN, viral page and hot-key stampede |
| S-27 | greenfield/standard | High-write fleet telemetry ingestion with bursts and 90-day retention |
| S-28 | greenfield/standard | Real-time collaborative editing, offline merge, version history |
| S-29 | greenfield/standard | Event-driven media processing: idempotent workers, retries, burst cost |
| S-30 | greenfield/standard | Monthly billing reconciliation and backfill with audit and reruns |
| S-31 | greenfield/standard | Multi-tenant SaaS isolation, noisy neighbor, export and deletion |
| S-32 | greenfield/standard | Offline-first mobile sync, conflict policy, delta sync |
| S-33 | feature/standard | Public partner API: versioning, rate limits, signed webhooks |
| S-34 | scaleup/standard | Multi-region deployment, EU/US data residency, DR and failover |
| S-35 | greenfield/standard | Adversarial anonymous file sharing: abuse limits, malware, takedown |

Lint every saved output with the right depth and mode: `python3 tools/lint_results.py evals/results`.
Findings are a mechanical check only; rubric dimensions and hard gates need a reader. The lint
shapes for new scenarios are read from the `Depth:` and `Mode:` lines in each scenario file.

## opencode web tools

`run_eval.py` writes an `opencode.json` into each run folder that denies web search and web fetch.
Without it, opencode cancels the whole run when the agent asks for web search (S-01, S-21 run 2).
With it, the agent gets a refusal and continues. Checked with opencode v2.4.3 on 2026-12-02.

## Testing another agent once its access works

`tools/run_eval.py` supports `codex`, `gemini`, `opencode`, `claude`, `cursor`, and `antigravity`. Each
run uses a read-only or plan mode where the agent has one, and copies the skill into the folder that
agent reads (`.agents/skills`, or `.claude/skills` for Claude Code).

| Agent | Before the first run | Status on 2026-12-02 |
| - | - | - |
| Gemini CLI | Fix the account tier error | Blocked: `IneligibleTierError` |
| Claude Code | Logged-in session; `--setting-sources project --strict-mcp-config` isolates it from your plugins and hooks | Tested 2026-12-02 |
| Cursor | Run `agent login` or set `CURSOR_API_KEY` | Blocked: login required |
| Antigravity | Make `agy -p "hi"` answer | Blocked: "empty conversation id" |

Smoke test for a newly working agent (replace `cursor`):

```bash
python3 tools/run_eval.py --variant baseline --agents cursor --scenarios S-10,S-09,S-19 --run 1
python3 tools/run_eval.py --variant skill    --agents cursor --scenarios S-10,S-09,S-19 --run 1
python3 tools/lint_results.py evals/results
```

Pass for a smoke test: the with-skill answer names its mode and depth, delivers a design for S-10 (not
only questions), shows arithmetic, and writes decision blocks. Record the result in
`evals/results/SUMMARY.md`.

## Known limits

- Usable test subjects so far: Codex CLI and opencode (checked 2026-12-02). Gemini CLI failed with a tier
  error; Antigravity (`agy`) failed to start a conversation; Cursor's agent needs a login. Claude Code runs
  from the logged-in session, isolated from the author's plugins and hooks with `--setting-sources project
  --strict-mcp-config`.
- opencode runs a free hosted model here (`seaglass-alpha-free` in the probes; named in output headers
  from the commit that parses stderr onward; the first opencode runs say "not recorded"). It is not a frontier model and may
  read the author's global instruction files, so read its results as a robustness check, not a benchmark.
- Codex follows its own final-answer style: it often writes bold titles instead of `##` headings.
  The lint script accepts bold headings for that reason.
- Codex sessions in this setup are read-only, so the agent cannot run the helper scripts here.
