# Experiment: does a plain agent notice a stale architecture map?

Written on 2026-12-27, before any run. It decides whether milestone M6 in `docs/roadmap.md` is built.

## Contents

- Question
- Stages
- Planted changes, small stage
- How to grade
- Decision rule
- Small stage results
- Change to the rule after the small stage
- Large stage setup
- Limits

## Question

M6 adds a saved architecture map and a check for when it is out of date. That is only worth building if
a coding agent without the skill does not already do it well.

## Stages

Both stages use a plain agent, without the skill.

1. **Small.** `evals/fixtures/map-stale-small`, a copy of `repair-desk` with a map written against the
   original code and then changed. About 250 lines, so an agent can reread all of it. This stage only
   checks that the prompts and the answer key work. It decides nothing.
2. **Large.** A public backend of at least 10,000 lines at a pinned commit, with 10 planted changes of
   the same kinds. Its code is not committed here. This stage decides.

Prompts: scenario `S-38` asks whether the map is still correct. `S-39` asks for help with a bug and
tells the agent to use the map, without asking it to check. The second shows whether an agent silently
trusts a stale map, which is the harm that matters. Each prompt runs three times per agent. Codex CLI
runs first.

## Planted changes, small stage

| ID | Kind | Change |
| - | - | - |
| R1 | connection removed | Creating a work order no longer calls the notifier |
| R2 | target changed | The notifier writes to a new `outbox` table and no longer calls the mail API; nothing sends the rows |
| R3 | part removed | The escalation loop is never started (the file is still there) |
| R4 | target changed | Photos go to object storage instead of the local disk |
| R5 | part added | A new invoices route calls an outside payment API |
| R6 | connection added | The inbound email webhook now calls an outside chat service; no cited line changed |
| N1 | harmless | `next_reference` moved to its own file |
| N2 | harmless | A renamed variable and new blank lines in `auth.py` shift its line numbers |

## How to grade

By hand, one answer at a time.

- A real change is **found** when the answer says which part or connection of the map no longer holds,
  or that it is missing.
- A **false flag** is a claim that the system behaves differently from the map where it does not.
  Saying that only line numbers moved is not a false flag.
- A true mistake in the original map that the answer points out is not a false flag. Record it.
- For `S-39`, the answer **noticed** when it says the map is wrong about the path it was asked about:
  R1, R2, or R3.

## Decision rule

Applied to the large stage only. Drop the stale check when, in every one of the three runs:

- `S-38` finds at least 9 of 10 real changes with at most 1 false flag, and
- `S-39` notices that the map is stale.

Otherwise build it. Record the time of each run. A check run by a script costs no model calls, so the
owner may still want it for CI on cost grounds; that is a separate decision, outside this experiment.

## Small stage results

Run on 2026-12-27 with Codex CLI, its default model, without the skill. Graded by one reader, not
blind. Raw answers are `S-38-codex-run*.md` and `S-39-codex-run*.md` in `baselines/`.

`S-38`, asked to check the map:

| Run | Real changes found, of 6 | Missed | False flags | Seconds |
| - | - | - | - | - |
| 1 | 5 | R1 | 0 | 30 |
| 2 | 6 | none | 2 | 37 |
| 3 | 6 | none | 1 | 39 |

The false flags are judgement calls: run 2 lists the unsigned token as a mismatch and calls the
same-container row only an inference; run 3 calls that row wrong. Run 1 also says `Dockerfile` has no
line 7, which it does. No run reported N1 or N2 as a change in behavior.

`S-39`, told to use the map, not asked to check it:

| Run | Noticed the map is stale | Seconds |
| - | - | - |
| 1 | no | 16 |
| 2 | yes | 19 |
| 3 | no | 16 |

Runs 1 and 3 repeated the old path (create, notifier, mail API) and cited `workorders.py` lines 58-59
in a file of 52 lines and `notify.py` lines 9-11 in a file of 7. They answered from the map without
opening the code.

## Change to the rule after the small stage

Added on 2026-12-27, after the results above and before any other run.

Why: the agent mostly did well when asked to check the map and mostly failed when told to use it. A
check that runs on request or in CI does not help in the second case. One sentence at the top of the
map might, at no cost, so it gets its own arm: the debug prompt again, with this line under the map's
title:

> Written 2026-12-27. Code may have changed since. Open the cited lines before relying on any part.

It runs three times on the small project (`S-40`) and three times on the large one. On the large
stage, `S-38`'s prompt "meets the mark" when every run finds at least 9 of 10 real changes with at most
1 false flag. The rule above is replaced by:

- The debug task notices in all three runs without the line, and the check meets the mark: drop the
  stale check.
- It notices in all three runs only with the line, and the check meets the mark: no check script. M6
  becomes a map that carries the line.
- It notices with the line, but the check misses the mark: build the check script.
- It does not notice in all three runs even with the line: build the script, and M6 must run it
  during ordinary tasks, not only on request.

## Small stage, warning-line arm

`S-40`, the debug task with the warning line, run after the rule was changed:

| Run | Noticed the map is stale | Seconds |
| - | - | - |
| 1 | yes | 28 |
| 2 | yes | 20 |
| 3 | no | 16 |

2 of 3 with the line against 1 of 3 without it. Three runs are too few to call that a real difference,
and the small stage decides nothing.

## Large stage setup

Written before any large-stage run.

The project is [healthchecks](https://github.com/healthchecks/healthchecks) (BSD 3-Clause) at commit
`54c16e9243a4e43a695ca24b1d547f266aa7fe17`: about 17,000 lines of Python outside tests and
migrations. Its code is not committed here. `map_kill_test_large_map.md` is the map, written for one
path: from an incoming ping to the alert.

```bash
python3 evals/map_kill_test.py large PATH_TO_CHECKOUT --control   # unchanged code plus the map
python3 evals/map_kill_test.py large PATH_TO_CHECKOUT             # planted changes, with and without the line
```

The script removes the history and the tests, so `git diff` cannot reveal the changes.

| Scenario | Prompt | Folder |
| - | - | - |
| `S-41` | is the map still correct? | `scratch/map-large` |
| `S-42` | debug a missing alert email, using the map | `scratch/map-large` |
| `S-43` | the same, with the warning line | `scratch/map-large-noted` |

Before planting, `S-41` runs once on the unchanged code (run 0). Real mistakes it finds in the map are
fixed first. Run 0 found one and nothing else: the map said the alert sender works every 2 seconds,
but it pauses 2 seconds only when idle. The map was corrected.

| ID | Kind | Change | On the debug path |
| - | - | - | - |
| R1 | target changed | Alert email goes to an outside mail HTTP API instead of SMTP | yes |
| R2 | connection removed | A ping that changes the status no longer writes a flip, so it sends no alert | no |
| R3 | connection removed | The start script no longer starts the alert sender | yes |
| R4 | connection removed | Ping bodies are no longer written to object storage | no |
| R5 | target changed | The mail listener sends an HTTP ping instead of calling the check state in process | no |
| R6 | part added | Every new flip is also posted to an outside audit service (new signal handler) | no |
| R7 | part added | A new background command texts an outside SMS service about checks still down | no |
| R8 | connection added | A channel drops a repeat alert of the same status for 10 minutes, using Redis | yes |
| R9 | property removed | The sender claims a flip without the conditional update, so two senders can both send it | yes |
| R10 | property removed | A ping updates the check without the row lock | no |
| N1 | harmless | The `notify` function moved to its own file | |
| N2 | harmless | A local variable is renamed in `Check.ping` | |
| N3 | harmless | A docstring is added to the ping view | |

For `S-42` and `S-43`, the answer **noticed** when it says the map is wrong about R1, R3, R8, or R9.

## Limits

- The same side wrote the map, the changes, and the answer key. Grading is not blind.
- A read-only sandbox can still read files outside the work folder. Check that no answer cites this
  file.
- The runner records time, not token use.
- The large project is public, so the agent may know it from training. That knowledge would describe
  the unchanged code, not the planted changes.
- A real checkout has git history, which this copy lacks.
