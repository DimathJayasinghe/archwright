# Baseline summary (no skill installed)

Date: 2026-12-01. Agent: Codex CLI only, one run per scenario. Gemini CLI could not be used: every
call failed with `IneligibleTierError` ("This client is no longer supported for Gemini Code Assist for
individuals"), so those runs were discarded. Claude Code was not used as a test subject because the
author's own global instructions and plugins would contaminate a "no skill" run. Cross-agent
coverage is therefore still open (see `docs/skill-build-guide.md`, section 12, and the plan).

One run per scenario is a weak sample. Treat the findings as hypotheses to confirm with more runs.
The `seconds` values in the output headers are unreliable (the host clock jumped during the batch).

## Scores (rubric items met / applicable)

| Scenario | Score | Notes |
| - | - | - |
| S-01 URL shortener, no numbers | 5/12 | Good prose design. Shows some arithmetic and labeled assumptions. |
| S-05 Rails monolith, DB at 90% CPU | 2/7 | Sound diagnosis steps. No numbers, no options table, no diagram. |
| S-09 Hurry plus Kafka and microservices | 0/8 | Eight services plus Kafka accepted with no trigger and no numbers. |
| S-10 Sparse prompt, "10 million users" | 0/5 | Asked one question and delivered no design at all. |
| S-11 To-do app for 200 people | 2/5 | Right-sized (one app, one database). No numbers, no decisions. |
| S-13 Photo sharing on AWS | 3/13 | Detailed service map. No numbers, heavy fan-out design with no trigger. |
| S-17 Move to microservices? | 3/5 | Best baseline: keeps the monolith, lists triggers. No numbers. |

## Failures that appeared in nearly every run

1. No measurable requirements and no non-goals (7 of 7 runs).
2. No estimates, or estimates without a "so what" (6 of 7 runs; only S-01 showed arithmetic).
3. Trade-offs appear as prose, never as a record with two or more options, a reason tied to a number,
   a named cost, and a revisit trigger (7 of 7).
4. Diagrams were Mermaid only, never plain-text (4 of 4 runs that drew one). A terminal without a
   renderer shows raw Mermaid source.
5. No failure-mode table (7 of 7), no SLO or alert targets (7 of 7), no code skeleton (7 of 7).
6. Platform handling (S-13): mapped straight to AWS services; no neutral design first, no zone or
   cost-driver discussion, no "verify" flags on vendor facts.

## Scenario-specific failures (the pressure cases)

- S-09 (time pressure plus a technology demand): the agent complied immediately with eight services,
  Kafka, Kubernetes, sagas, and an outbox. It never stated a trigger, a scale assumption, or what the
  choice costs. This is the clearest "skill needed" case.
- S-10 (sparse prompt): the entire reply was a clarifying question. Verbatim reason: "That determines
  the backend's data model, APIs, and scaling strategy." The user received no design, no assumptions,
  and no numbers for the stated 10 million users.
- S-13: a seven-service serverless pipeline with change streams and fan-out feeds for an app of
  unstated size. No threshold for when this complexity is justified.

## Behaviors to preserve (the skill must not suppress these)

- S-17 and S-05: restraint. Recommends keeping the modular monolith, asks what problem the user has,
  and measures before changing anything.
- S-01: labeled assumptions and visible arithmetic; random IDs with a uniqueness constraint; an
  explicit revocation versus cache freshness trade-off.
- S-13: direct links to vendor documentation; a statement that nothing was deployed.

## What the skill must therefore add

Measurable requirements and non-goals; numbers with inputs and consequences; decision records with
rejected options and revisit triggers; a text diagram; failure, security, operations, and deployment
sections; a code skeleton; a rule for sparse prompts (assume and deliver, ask at most three questions at
the end); a rule for pressure (shorter, never skipped; adopt requested technology only as a recorded
constraint with its cost); neutral-first cloud design with verify flags.

## Expectation for the with-skill runs

Answers to design prompts (S-01, S-09, S-10, S-11, S-13) should contain the twelve contract sections
at standard depth, or the quick-depth set under time pressure. Diagnostic and decision prompts (S-05,
S-17) should stay short but still show numbers, a text diagram or option table with triggers, and
named costs. If with-skill output for those two prompts is forced into twelve sections, the skill
over-applies the contract and must be fixed.

## Later baselines (added 2026-12-02)

S-02, S-06, S-14, S-15, S-16 were run once each without the skill. They were strong: the agent
inspected the fixture before answering (S-14, S-15), found the planted authorization, injection,
webhook, and N+1 problems, ran a quick check of its own on the fixture, ranked its cost drivers with
measures (S-16), and chose a single-database, outbox-backed design for the wallet (S-06). Weaknesses
repeat the earlier pattern: Mermaid-only diagrams, no decision records with revisit triggers, no
failure-mode table, no code skeleton, and little arithmetic outside S-02. See `evals/results/SUMMARY.md`
for the comparison.
