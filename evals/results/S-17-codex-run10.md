<!-- scenario: S-17 | agent: codex | variant: skill | run: 10
     date: 2026-12-02 | exit: 0 | seconds: 34 | skill: 394033f
     prompt: We have a modular monolith with 8 developers. Should we move to microservices? -->

Decide: **Probably not yet. With 8 developers and an existing modular monolith, I’d keep it unless you can identify a specific problem that service separation would solve.**

Assumption A1: you operate as one team, and no module currently needs independent scaling, deployment, or failure isolation. Team size alone doesn’t settle the decision, but your existing modular boundaries already provide a useful foundation.

Microservices add network failures, cross-service consistency, deployment coordination, and debugging work. Automated deployment, monitoring, and incident response need to support that extra complexity. [Microservice prerequisites](https://martinfowler.com/bliki/MicroservicePrerequisites.html)

The numbers that matter are release delays caused by coordination, incidents spreading between modules, resource consumption by module, and engineering time spent on operations. For illustration—not a forecast—if extra operations consume one developer’s capacity, that is **1 / 8 = 12.5% of your team**.

```text
D1  Keep the modular monolith
    Context   : 8 developers; existing module boundaries.
    Options   : (a) Keep monolith  (b) Extract services.
    Chosen    : (a), assuming A1.
    Because   : A1 gives no demonstrated need for independent operation.
    Gave up   : Independent deployment, scaling, and process isolation.
    Revisit if: A module repeatedly blocks releases, dominates scaling cost,
                or causes incidents that require stronger isolation.
```

If such a trigger appears, extract **one well-bounded capability**, with clear data ownership and a team responsible for operating it:

```text
Keep now:  Module A -- synchronous in-process call --> Module B
           Both within one deployable application

If justified:
           Core app -- explicit network API --> Extracted capability
           Separate deployment and data ownership
```

Before extracting, establish a baseline and a measurable success target—for example, reducing release-blocked engineering hours. If releases still require coordinated changes across both sides, you’ve gained little independence.

**What is prompting the move: slow releases, scaling costs, reliability problems, or difficulty maintaining the code?** My default above assumes none has yet been traced to the shared deployment boundary.
