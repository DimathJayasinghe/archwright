# Experiment: does a plain agent notice a stale architecture map?

Written on 2026-12-27, before any run. It decides whether milestone M6 in `docs/roadmap.md` is built.

## Contents

- Question
- Stages
- Planted changes, small stage
- How to grade
- Decision rule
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

## Limits

- The same side wrote the map, the changes, and the answer key. Grading is not blind.
- A read-only sandbox can still read files outside the work folder. Check that no answer cites this
  file.
- The runner records time, not token use.
