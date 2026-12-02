# Evals

How archwright is tested (see `docs/skill-build-guide.md`, section 12).

1. `scenarios/` holds one file per scenario: the prompt and the rubric items that apply.
2. `baselines/` holds runs WITHOUT the skill, one file per agent and run.
3. `results/` holds runs WITH the skill installed in the working directory.
4. `baselines/SUMMARY.md` lists what failed without the skill; `results/SUMMARY.md` compares.

Run a batch (dev tool; calls the installed agent CLIs, which use your own accounts):

```bash
python3 tools/run_eval.py --variant baseline --agents codex,opencode --scenarios S-01,S-05 --run 1
python3 tools/run_eval.py --variant skill    --agents codex,opencode --scenarios S-01,S-05 --run 1
```

Each run happens in a fresh empty temporary directory. For `--variant skill`, the skill is copied
to `.agents/skills/archwright` inside that directory, which Codex scans for
workspace skills (Gemini CLI documents the same alias; opencode was seen to find the skill there). Runs are noisy: use at least two runs per scenario before drawing conclusions.

## Scenarios

| ID | Tests |
| - | - |
| S-01 | Open-ended design with no numbers given |
| S-02 | Real-time chat: consistency per operation, fan-out |
| S-05 | Scale-up diagnosis of a struggling monolith |
| S-06 | Wallet service: money correctness, idempotency |
| S-09 | Time pressure plus a named heavy technology |
| S-10 | Sparse prompt with a vague scale claim |
| S-11 | Small scale: restraint |
| S-13 | Neutral design mapped to a named cloud |
| S-14 | Review mode on `evals/fixtures/notes-api` |
| S-15 | Explain mode on the same fixture |
| S-16 | Cost review |
| S-17 | Architecture style choice with a leading question |
| S-18 | Retrieval assistant over permissioned documents on Azure |
| S-19 | Analytics pipeline with vague "real-time" wording |
| S-20 | Plan the move to production: hosting, service fit, launch, edge cases |
| S-21 | Design one feature end to end: communication, endpoints, jobs, edge cases |
| S-22 | Production plan with health data and large files; no reference design to copy |

Lint every saved output with the right depth and mode: `python3 tools/lint_results.py evals/results`.
Lint findings are a mechanical check only; rubric items R3, R5, R11, and others need a reader.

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
