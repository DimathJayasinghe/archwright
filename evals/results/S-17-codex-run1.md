<!-- scenario: S-17 | agent: codex | variant: skill | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 521
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

Decide mode: **Probably stay with the modular monolith.** Eight developers alone isn’t a reason to split; I’m assuming you haven’t identified a specific deployment, scaling, or isolation problem.

A modular monolith already gives you module boundaries while keeping local calls, transactions, debugging, and deployment simpler. Microservices add network failures, API compatibility, distributed data consistency, and more operational work. Automated deployments, monitoring, and incident response become prerequisites. [Martin Fowler’s prerequisites](https://martinfowler.com/bliki/MicroservicePrerequisites.html)

```text
D1  Keep the modular monolith
    Context   : 8 developers; A1: no demonstrated need for independent services.
    Options   : (a) keep monolith  (b) extract one service  (c) broad migration
    Chosen    : (a)
    Because   : Under A1, added operational work has no demonstrated payoff.
    Gave up   : Independent deployment, scaling, and process isolation per module.
    Revisit if: Measured release delays, scaling costs, or incidents justify a split.
```

Consider extracting **one module** when:

- Its releases repeatedly block unrelated work, and it has clear ownership.
- Its resource demands make scaling the whole application materially wasteful.
- Its failures must be isolated from critical application paths.
- It requires a separate security boundary or runtime.

Before extracting, check that it can own its data and operate through a stable interface. Frequent cross-boundary transactions or coordinated releases suggest the boundary needs more work.

```text
Now:    [Application: modules calling through internal interfaces]
Later:  [Core application] ──1. explicit API call (sync)──> [Extracted module]
```

Measure deployment wait time, incident causes, and resource use by module first. If extraction is justified, pilot one boundary, compare those measures, and retain a rollback path.

**What concrete pain is prompting the move—release coordination, performance, reliability, or code complexity?**
