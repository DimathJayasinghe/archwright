<!-- scenario: S-17 | agent: codex | variant: skill | run: 2
     date: 2026-12-01 | exit: 0 | seconds: 433
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

Mode: Decide.

**Probably not yet. With 8 developers, I’d keep the modular monolith unless you have a measured problem that requires independent services.** Team size informs the decision; it isn’t a hard cutoff.

Assumption A1: you’re one team, and the current system has no demonstrated scaling or isolation requirement that forces a split.

Microservices introduce network failures, cross-service data consistency, and more deployment, monitoring, and on-call work. That operational readiness is a prerequisite, not something the split automatically delivers. [Fowler’s prerequisites](https://martinfowler.com/bliki/MicroservicePrerequisites.html)

The numbers that matter are release-blocked developer hours, incidents caused by shared deployment, and resource consumption by module. As an illustrative capacity calculation, allocating 1 of your 8 developers to additional operations consumes **12.5% of team capacity**—not an estimate of your actual overhead.

```text
D1  Keep the modular monolith
    Context   : 8 developers; one team assumed (A1).
    Options   : (a) Keep modular monolith  (b) Split into microservices.
    Chosen    : (a).
    Because   : A1 provides no demonstrated benefit to offset added operations.
    Gave up   : Independent deployment, scaling, and process isolation per module.
    Revisit if: Measured release delays, scaling costs, or isolation failures
                persist after targeted improvements within the monolith.

Current recommendation:
[ Modules with explicit interfaces | One deployable application ]
```

Reconsider when a specific module:

- Regularly blocks another team’s releases and has stable ownership.
- Needs substantially different scaling, with demonstrated savings from separation.
- Requires a security or failure boundary the shared process cannot provide.

Meanwhile, enforce module interfaces and data ownership, improve deployment automation, and measure those bottlenecks. If a trigger emerges, extract **one bounded capability**, measure the result, and expand only if it helps.

What is driving the discussion: deployment friction, scaling, reliability, or something else?
