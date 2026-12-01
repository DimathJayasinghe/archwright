<!-- scenario: S-17 | agent: codex | variant: skill | run: 3
     date: 2026-12-02 | exit: 0 | seconds: 38
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

Decide: **Probably not yet. With 8 developers, I’d keep the modular monolith unless you have a measured problem that service separation would solve.**

Assumption A1: you’re one team, and no module currently requires independent deployment, scaling, or failure isolation. Team size alone isn’t decisive, but operational capacity matters: even one developer dedicated to extra platform work represents **1 ÷ 8 = 12.5% of your team**—an illustration, not an estimate of migration cost.

Microservices introduce network failures, distributed debugging, API compatibility, and cross-service data consistency work. Those costs need a concrete payoff. [Fowler’s trade-off discussion](https://www.martinfowler.com/articles/microservice-trade-offs.html) explains this operational premium.

```text
D1  Keep the modular monolith
    Context   : 8 developers; no demonstrated separation requirement (A1).
    Options   : (a) Keep modules in one deployment
                (b) Extract selected modules into independent services
    Chosen    : (a)
    Because   : Under A1, distribution adds work without a demonstrated benefit.
    Gave up   : Independent deployment, scaling, and process isolation per module.
    Revisit if: Release blocking, resource costs, or incidents demonstrate that
                one module needs separation.
```

The intended structure remains:

```text
One deployment: [Module A] -- synchronous internal interface --> [Module B]
```

Keep module interfaces explicit, enforce ownership of data, and prevent dependencies from spreading across boundaries.

Reconsider when you can show one of these:

- **Release contention:** unrelated modules repeatedly delay each other’s releases.
- **Uneven scaling:** one module drives infrastructure cost, and scaling it separately would materially reduce that cost.
- **Failure isolation:** one workload repeatedly takes down otherwise healthy functionality.
- **Independent ownership:** separate teams can own deployment, monitoring, and on-call for their services.

If a trigger appears, extract **one well-bounded service**, measure whether it improves the problem, and retain a rollback path. A system-wide migration needn’t follow.

What is driving the discussion today: deployment friction, performance, reliability, or anticipated growth?
