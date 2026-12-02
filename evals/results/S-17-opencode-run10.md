<!-- scenario: S-17 | agent: opencode | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 119 | skill: ea37f0e | model: seaglass-alpha-free
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

**Mode: Decide | Depth: standard**

**No. Don't move to microservices on this information.** You already have the main thing microservices are sold for: clean module boundaries. At 8 developers no trigger fires; the move would swap a simple operations story for distributed-systems costs you'd have to staff.

## Context

- **C1:** today you're a modular monolith: one deployable, boundaries exist, in-process calls, likely one shared schema (inferred from "modular monolith"; not verified against a repo). Quality of the boundaries isn't stated; a "modular" name doesn't prove no cycles or leaked internals.
- **C2:** 8 developers; no split given, read as one team or a few small squads sharing one codebase, one pipeline, one release cadence.
- **C3:** nothing stated about load, hotspots, scaling, SLOs, release conflicts, runtime needs, or operational maturity.

As-is (C1):

```text
+---------------------------------+
| app (one process, one deploy)   |
| +-------+ +-------+ +-------+   |
| | mod A | | mod B | | mod C |   |
| +-------+ +-------+ +-------+   |
+---------------------------------+
    | in-process sync calls (no network)
    v
+-----------+
| database  |
+-----------+
```

## Labeled assumptions (unknown; flip any and re-check)

- **A1:** shipping isn't blocked by other teams' work today (measure contention).
- **A2:** no measured per-module hotspot; whole-app scaling isn't shown insufficient (measure per-module load).
- **A3:** one runtime; no per-part SLO or compliance/data-residency boundary.

## Numbers that matter (what would change the answer)

- deploy frequency + lead time; release contention on a shared pipeline (C2).
- per-module load (CPU, memory, DB QPS, storage); any module needing Nx scaling vs. the rest; whole-app scaling cost (A2).
- number of independent teams/squads needing independent releases; target cadence; org structure forcing service boundaries (Conway) (C2).
- failure-isolation need: per-part SLO, blast-radius limits, independent availability (A3).
- platform maturity: CI/CD per service, containers, observability, on-call; what a distributed system would cost to run with 8 devs (C3).
- transaction patterns: shared-DB transactions today vs. need for eventual consistency/sagas across services.

```text
D1  Move from modular monolith to microservices
    Context   : C1 already-modular; C2 8 devs; trigger for (b) absent.
                Microservices are licensed by "many teams, independent
                release needs" and exclude "one small team"; avoid them
                with "small team, unclear domain, weak tooling".
                Unknown scale -> start simple, set scale triggers (A1-A3).
    Options   : (a) stay modular monolith; tighten boundaries; enforce
                module contracts; fix pain inside the monolith
                (b) restructure as microservices; independent deploy +
                scale per service; separate stores; gateway/mesh; sagas
    Chosen    : (a)
    Because   : C1 modularity does not require network splits; C2 one
                small team, one cadence; no measured trigger (A1-A3);
                C2/C3 numbers would have to show "many teams, independent
                release needs" first
    Gave up   : per-service independent deploy/scale; polyglot persistence;
                hard failure isolation; per-team autonomy. Costs in (b)
                not taken: network failure, eventual consistency, sagas,
                tracing, contract testing, N deploy pipelines, ops load
    Revisit if: see Revisit trigger
```

## Revisit trigger (observable; revisit one at a time)

1. **Independent-release need rises:** multiple squads; deploys blocked on a shared pipeline; measured lead-time/queue growth → fix pipeline + boundaries first, then extract one service.
2. **One module measurably diverges:** needs different scaling (Nx CPU/mem/DB), different runtime, different hardware, or different SLO/blast-radius → extract that module as **one** service (strangler fig); keep the rest monolith.
3. **Separate team ownership or separate compliance/data boundary** for part of the system → coarse service split ("service-based", few services), not fine-grained microservices.
4. **Failure in one module measurably causes unrelated outages** and isolation is a stated requirement → extract hot/fragile module with async edge.

**Also cheap inside a monolith first (not microservices):** verify module boundaries (no cycles, no leaked internals), separate schema per module, per-module tests, independent testability, async queue at slow edges.

If the real question is a specific pain (a module won't scale, releases block each other, one part needs its own SLO), name it and the numbers — that would change the call.
