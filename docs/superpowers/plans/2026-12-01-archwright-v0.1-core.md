# Archwright v0.1 Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the first installable `archwright` skill: `SKILL.md`, the core reference files, templates, and verified helper scripts (output lint, napkin calculator, skill validator).

**Architecture:** One skill directory `skills/archwright/` (router `SKILL.md`, `references/`, `scripts/`, `assets/`) plus dev-only `tools/` (validator, tests) and `evals/`. Scripts are stdlib-only Python and fully unit-tested; the skill text is written only after baseline failures are recorded (red-green-refactor from the build guide section 12).

**Tech Stack:** Python 3.9+ stdlib (`argparse`, `re`, `unittest`, `dataclasses`), Markdown.

**Spec:** `docs/skill-build-guide.md` (sections 3, 4, 5, 8, 12, 13) and `docs/knowledge-inventory.md` (Parts C and E).

## Global Constraints

- Skill name and directory: `archwright`; `name` must equal the directory name.
- Frontmatter `description` <= 1024 chars; `SKILL.md` < 500 lines; reference files one level deep from `SKILL.md`, each starting with a "When to read this" line.
- Scripts: Python stdlib only, `from __future__ import annotations`, run as `python3 <script>`; never invoked by bare path in prose.
- Output contract limits: diagram and table lines <= 100 columns; Unicode box characters; no emoji; no meaning carried by color.
- Decision block fields, exactly: `Context`, `Options`, `Chosen`, `Because`, `Gave up`, `Revisit if` (optional `Risk`). At least two options.
- Skill content is tool-neutral: no vendor tool, command, or model names.
- Own words; no third-party text; every number in skill files is computed in the file or marked as an estimate.
- Tests run with `python3 -m unittest discover -s tools/tests -v` from the repo root.
- Commit after each task with a conventional message ending in `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- Empty input or whitespace-only answer given to the lint: reports missing sections, does not crash.
- Windows line endings (`\r\n`) and tab characters in a diagram: width and alignment checks still work.
- Unclosed code fence in an answer: lint reports it instead of silently swallowing the rest.
- Box whose right border is broken by an arrow row: alignment check must not false-positive on the canonical worked example.
- Napkin inputs of zero, negative, or non-numeric values: clear error message and non-zero exit, no traceback.
- A skill directory whose `SKILL.md` has no frontmatter or a name with uppercase or `--`: validator reports each rule violated.

---

### Task 1: Output lint (`lint_output.py`)

**Files:**
- Create: `skills/archwright/scripts/lint_output.py`
- Test: `tools/tests/test_lint_output.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Finding: code: str; line: int; message: str`
  - `def lint(text: str, depth: str = "standard", max_width: int = 100) -> list[Finding]`
  - `def check_width(text: str, max_width: int) -> list[Finding]` (code blocks only)
  - `def check_fences(text: str) -> list[Finding]` (code `UNCLOSED_FENCE`)
  - `def check_box_alignment(text: str) -> list[Finding]` (code `BOX_MISALIGNED`)
  - `def check_sections(text: str, depth: str) -> list[Finding]` (code `MISSING_SECTION`)
  - `def check_decisions(text: str) -> list[Finding]` (codes `DECISION_FIELD`, `DECISION_OPTIONS`, `DECISION_BECAUSE`, `DECISION_REVISIT`)
  - `def check_references(text: str) -> list[Finding]` (code `UNDEFINED_REF`; only `F#`, `N#`, `D#`)
  - `def check_emoji(text: str) -> list[Finding]` (code `EMOJI`)
  - CLI: `python3 lint_output.py [--depth quick|standard|deep] [--max-width N] [FILE]` (stdin when FILE omitted or `-`); prints `LINT <code> line <n>: <message>`; exit 0 when no findings, 1 otherwise.
  - Required section keywords (case-insensitive heading at line start, optional `N.` prefix): standard and deep = `REQUIREMENTS, NAPKIN, ARCHITECTURE, DATA MODEL, FLOW, DECISIONS, FAILURE, SECURITY, DEPLOYMENT, OPERATIONS, CODE SKELETON, EVOLUTION`; quick = `REQUIREMENTS, NAPKIN, ARCHITECTURE, DECISIONS, FAILURE`.
  - Decision block start: a line matching `^\s*D(\d+)\s{2,}\S`. Block ends at the next decision start or a line matching `^\d+\.\s+[A-Z]`.

- [ ] **Step 1: Write failing tests** in `tools/tests/test_lint_output.py` (load module via `sys.path.insert(0, "skills/archwright/scripts")`). Test names and assertions:
  - `test_clean_example_passes`: `lint(open("skills/archwright/assets/worked-example.md").read()) == []` (this test fails until Task 3 creates the file; mark with a skip guard only if the file is missing).
  - `test_empty_input_reports_missing_sections`: `lint("")` has one `MISSING_SECTION` per standard keyword (12) and no exception.
  - `test_width_flags_101_char_code_line`: a fenced block with a 101-char line yields one `Finding` with code `WIDTH` and the correct 1-based line; a 100-char line yields none; the same long line outside a fence yields none.
  - `test_crlf_and_tabs_do_not_crash`: text with `\r\n` and a tab inside a fenced block still returns a list.
  - `test_unclosed_fence`: text with one opening fence and no closing fence yields exactly one `UNCLOSED_FENCE`.
  - `test_box_misaligned_right_border`: a 3-row box whose middle row has `│` one column short yields `BOX_MISALIGNED`; the same box aligned yields none.
  - `test_box_with_arrow_out_of_right_border_ok`: row `│ a │───▶│ b │` style two-box row with aligned borders yields none.
  - `test_decision_requires_all_fields`: a block missing `Gave up` yields `DECISION_FIELD` naming it.
  - `test_decision_needs_two_options`: `Options   : (a) only one` yields `DECISION_OPTIONS`.
  - `test_decision_because_needs_evidence`: `Because   : best practice` yields `DECISION_BECAUSE`; `Because   : A2 says 90% hit` yields none.
  - `test_decision_revisit_must_be_observable`: `Revisit if: if needed` yields `DECISION_REVISIT`.
  - `test_undefined_reference`: text citing `N9` where only `N1` is defined yields `UNDEFINED_REF`.
  - `test_emoji_flagged_arrows_allowed`: a rocket emoji yields `EMOJI`; `▶ ▼ ◀ ─ │` yield none.
  - `test_cli_exit_codes`: `subprocess.run([sys.executable, script, "-"], input="", ...)` returns 1; the clean example returns 0.
- [ ] **Step 2: Run** `python3 -m unittest tools.tests.test_lint_output -v` (add `tools/tests/__init__.py`). Expected: ImportError/FAIL.
- [ ] **Step 3: Implement** the functions above in `lint_output.py`. Normalize `\r\n` to `\n` first; treat a tab as 4 columns when measuring width. Box check: for each `┌` at column c find the next `┐` at column d on the same row, then scan down: every row must have `│`, `├` or `└` at c and `│`, `┤` or `┘` at d (a `┬` or `┴` is allowed on border rows), and a `└` at c must appear before the block ends.
- [ ] **Step 4: Run** the test module. Expected: all pass except the example test if Task 3 is not done (it passes after Task 3).
- [ ] **Step 5: Commit** `feat: add output contract lint with tests`.

### Task 2: Napkin calculator (`napkin.py`)

**Files:**
- Create: `skills/archwright/scripts/napkin.py`
- Test: `tools/tests/test_napkin.py`

**Interfaces:**
- Produces:
  - `def availability_budget(target_pct: float) -> dict[str, float]` keys `minutes_per_month` (30-day month, 43,200 min) and `minutes_per_year` (365 days). Raises `ValueError` unless `0 < target_pct < 100`.
  - `def requests_per_second(daily_requests: float, peak_factor: float = 3.0) -> tuple[float, float]` `(avg, peak)` using 86,400 s/day.
  - `def storage_tb(records_per_day: float, bytes_per_record: float, years: float, replication: int = 3) -> dict[str, float]` keys `raw_tb`, `replicated_tb` (decimal TB, 1e12 bytes).
  - `def egress_gbit_s(daily_bytes_out: float, peak_factor: float = 3.0) -> tuple[float, float]` `(avg, peak)`.
  - `def servers_needed(peak_rps: float, rps_per_server: float, headroom: float = 0.3, spare: int = 1) -> int` = `ceil(peak_rps / (rps_per_server * (1 - headroom))) + spare`.
  - `def cache_avg_latency_ms(hit_rate: float, cache_ms: float, db_ms: float) -> float`.
  - CLI subcommands `avail`, `rps`, `storage`, `egress`, `servers`, `cache`; each prints the formula with the inputs substituted, then the result; invalid input prints `error: ...` to stderr and exits 2.
  - All functions raise `ValueError` for negative or zero inputs where meaningless (documented per function).

- [ ] **Step 1: Write failing tests** (`tools/tests/test_napkin.py`):
  - `availability_budget(99.9)["minutes_per_month"] == 43.2` (approx, 1e-6) and `minutes_per_year` approx `525.6`; `99.95` month approx `21.6`.
  - `requests_per_second(100e6 * 100 / 30, 3)` average approx `3858.02`, peak approx `3 x` that (rel 1e-3).
  - `storage_tb(100e6 * 12 / 365, 500, 5, 3)` approx `raw_tb 3.0` (rel 0.03) and `replicated_tb` = 3 x raw.
  - `egress_gbit_s(200e12)` average approx `18.52` (200e12 x 8 / 86400 / 1e9).
  - `servers_needed(7000, 1000)` == `11` (7000 / 700 = 10 -> +1 spare).
  - `cache_avg_latency_ms(0.8, 1, 20) == 4.8` and `cache_avg_latency_ms(0.95, 1, 20) == 1.95` (approx).
  - `availability_budget(100)`, `availability_budget(0)`, `requests_per_second(-1)`, `servers_needed(10, 0)`, `cache_avg_latency_ms(1.2, 1, 2)` each raise `ValueError`.
  - CLI: `napkin.py avail 99.95` exits 0 and output contains `21.6`; `napkin.py avail abc` exits 2 with no `Traceback` in stderr.
- [ ] **Step 2: Run** `python3 -m unittest tools.tests.test_napkin -v`. Expected: ImportError.
- [ ] **Step 3: Implement** the functions in `napkin.py` using `math.ceil`; CLI via `argparse` subparsers; wrap `ValueError` and argparse type errors into exit 2.
- [ ] **Step 4: Run** tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: add napkin math calculator with tests`.

### Task 3: Assets and worked example

**Files:**
- Create: `skills/archwright/assets/design-template.md`, `decision-block.md`, `nfr-table.md`, `worked-example.md`

**Interfaces:**
- Consumes: Task 1 `lint` (the worked example must lint clean at standard depth).
- Produces: `assets/worked-example.md`: full standard-depth URL shortener design using the guide's section 8.7 content, expanded so every section 1-12 exists (section 9 is DEPLOYMENT AND CLOUD with a three-cloud mapping table), every decision D1-D5 is a full six-field block, a failure-mode table with at least 4 rows, a security table, an operations section, a code skeleton, and an evolution section. Diagrams are the two in the guide (7-char example code `Qm4tB8z`).

- [ ] **Step 1:** Write the three templates as fill-in skeletons with the exact section headings and field names from the Global Constraints.
- [ ] **Step 2:** Write `worked-example.md`, expanding the guide's 8.7 example per the Interfaces block.
- [ ] **Step 3: Run** `python3 skills/archwright/scripts/lint_output.py skills/archwright/assets/worked-example.md`. Expected: no output, exit 0. Fix the example (not the lint) for genuine findings; fix the lint only for false positives, adding a regression test.
- [ ] **Step 4: Run** the full test suite. Expected: PASS including `test_clean_example_passes`.
- [ ] **Step 5: Commit** `feat: add output templates and lint-verified worked example`.

### Task 4: Skill validator (`tools/validate_skill.py`)

**Files:**
- Create: `tools/validate_skill.py`
- Test: `tools/tests/test_validate_skill.py`

**Interfaces:**
- Produces:
  - `def validate(skill_dir: str) -> list[str]` returning human-readable violations; empty list when valid.
  - Rules: `SKILL.md` exists; frontmatter parses (between `---` fences, simple `key: value` and `>-` folded scalars); `name` matches `^[a-z0-9]+(-[a-z0-9]+)*$`, length <= 64, equals directory name; `description` non-empty and <= 1024 chars; no unknown top-level keys beyond `name, description, license, compatibility, metadata, allowed-tools`; `SKILL.md` < 500 lines; every Markdown link or backticked path of the form `references/...`, `scripts/...`, `assets/...` in `SKILL.md` exists; every file in `references/` starts (within its first 5 lines) with a line containing `When to read this`; no file under `references/` is nested deeper than one level except `references/designs/`.
  - CLI: `python3 tools/validate_skill.py skills/archwright`; prints violations, exit 1 if any.

- [ ] **Step 1: Write failing tests** using `tempfile` dirs: valid minimal skill passes; uppercase name, `--` in name, name != directory, missing frontmatter, 1025-char description, 501-line body, missing referenced file, reference file lacking "When to read this" each yield exactly one violation naming the rule.
- [ ] **Step 2: Run** tests. Expected: ImportError.
- [ ] **Step 3: Implement** `validate` with a small frontmatter parser (no YAML dependency).
- [ ] **Step 4: Run** tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: add skill validator with tests`.

### Task 5: Baselines (red)

**Files:**
- Create: `evals/README.md`, `evals/rubric.md`, `evals/scenarios/S-01.md`, `S-05.md`, `S-09.md`, `S-10.md`, `S-11.md`, `S-13.md`, `S-17.md`, `evals/baselines/<scenario>-run<n>.md`, `evals/baselines/SUMMARY.md`

**Interfaces:**
- Consumes: build guide section 12.2 prompts and 12.3 rubric (copy the rubric into `rubric.md` verbatim from the guide, as our own text).
- Produces: `evals/baselines/SUMMARY.md` listing, per scenario, which rubric items failed and the exact shortcuts or rationalizations seen (quoted from the saved runs). Task 6 writes guidance only for failures listed here.

- [ ] **Step 1:** Write the five scenario files (prompt plus applicable rubric items).
- [ ] **Step 2:** Run each prompt without the skill installed, 2 runs each (S-13 on one cloud only), in a clean working directory; save raw outputs verbatim.
- [ ] **Step 3:** Score each run with the rubric and `lint_output.py` (informational), and write `SUMMARY.md`.
- [ ] **Step 4: Commit** `test: record baseline runs without the skill`.

### Task 6: `SKILL.md` and core references (green)

**Files:**
- Create: `skills/archwright/SKILL.md`, `references/workflow.md`, `references/output-contract.md`, `references/estimation.md`, `references/decisions-playbook.md`, `references/diagrams.md`, `references/review-mode.md`, `references/architecture-styles.md`, `references/hosting-models.md`, `references/cloud-mapping.md`, `references/cloud-foundations.md`

**Interfaces:**
- Consumes: Task 5 failure list; Task 1-3 scripts and assets; inventory Parts C and E (decision triggers and guardrails in own words).
- Produces: `SKILL.md` per build guide section 5 (frontmatter draft in guide section 5, purpose, mode selection, compact workflow with exit criteria, contract summary, reasoning standard, guardrails with replacement behaviors, reference routing table, done checklist that runs `python3 scripts/lint_output.py` when a shell exists). Each reference follows guide section 11.

- [ ] **Step 1:** Draft `SKILL.md` addressing only failures in `SUMMARY.md`; use a positive template form for shape failures and a prohibition plus rationalization table for pressure failures.
- [ ] **Step 2:** Write the ten references (`output-contract.md` carries the full contract from guide section 8; `decisions-playbook.md` carries Part C as a table plus how to write blocks; `architecture-styles.md`, `hosting-models.md`, `cloud-mapping.md`, `cloud-foundations.md` carry inventory Parts F and G in own words, with the service map flagged "verify against vendor docs" and every row cross-checked against the vendor comparison pages in `docs/sources.md`).
- [ ] **Step 3: Run** `python3 tools/validate_skill.py skills/archwright`. Expected: exit 0.
- [ ] **Step 4: Commit** `feat: add archwright SKILL.md and core references`.

### Task 7: With-skill runs (green check) and install helper

**Files:**
- Create: `evals/results/<scenario>-run<n>.md`, `evals/results/SUMMARY.md`, `tools/install.sh`

**Interfaces:**
- Consumes: Tasks 5 and 6.
- Produces: `tools/install.sh --agent claude|codex|gemini|generic --scope user|project [--dry-run]` copying `skills/archwright` to `~/.claude/skills/`, `~/.agents/skills/` (codex and gemini user), `.agents/skills/` (project), or a given `--dest`; refuses to overwrite an existing directory without `--force`.

- [ ] **Step 1:** Install the skill into a temp destination with `--dry-run`, verify the printed copy plan, then install for real into a scratch directory used by the eval runs.
- [ ] **Step 2:** Re-run the five scenarios with the skill, 2 runs each; save outputs; score with rubric and lint.
- [ ] **Step 3:** Write `evals/results/SUMMARY.md` comparing baseline and with-skill per rubric item; list remaining failures as input for the refactor pass.
- [ ] **Step 4: Commit** `test: record with-skill runs and add install helper`.

### Task 8: Docs sync and push

**Files:**
- Modify: `README.md` (status, install, usage), `docs/skill-build-guide.md` (milestone checklist ticks)

- [ ] **Step 1:** Update README status to v0.1 core with the verified install paths only.
- [ ] **Step 2:** Run the full test suite and the validator. Expected: all pass.
- [ ] **Step 3: Commit** `docs: update status for v0.1 core` and `git push`.

---

**Deferred to the next plan (v0.2):** per-cloud deep dives (AWS, Azure, Google Cloud), cloud design variants, IaC snippets, topic reference packs (data and storage, scaling and caching, communication, reliability, security, delivery and ops, cost and evolution), reference designs, `diagram.py`, cross-agent smoke tests, remaining scenarios S-02..S-04, S-06..S-08, S-12.
