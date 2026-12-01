# Review and explain mode

When to read this: the user asks to review, audit, explain, or visualize an existing system, repository, or
architecture, or to plan how to improve or migrate one.

## Contents
1. Inspect before answering
2. Build the as-is picture
3. Explain why it looks this way
4. Find risks
5. Propose incremental changes
6. Output for these modes

## 1. Inspect before answering

If you can read files, inspect first. Order that works for most backends:

1. Layout and manifests: top-level directories, dependency files, build and run scripts, container and
   infrastructure files.
2. Entry points: servers, routers, handlers, scheduled jobs, workers, consumers.
3. Data layer: schemas, migrations, ORM models, queries, caches, search indexes, file storage.
4. Integration points: outbound HTTP clients, queues and topics (producers and consumers), webhooks,
   third-party SDKs.
5. Configuration: environment variables, feature flags, secrets handling (names only, never print
   secret values).
6. Delivery and operations: tests, CI configuration, deploy files, logging, metrics, tracing, health
   endpoints.
7. Existing documentation and decision records.

If you cannot read files, ask the user to paste the directory tree and the few files that matter, and
mark everything you infer as "(inferred)".

## 2. Build the as-is picture

- Components: deployable units, data stores, queues, caches, external systems, and who owns each.
- Flows: the two or three most important requests end to end, with sync versus async marked.
- Data: main entities, where each lives, which component writes it, which reads it.
- Mark each statement "(observed: file)" or "(inferred)". Cite file paths and line numbers when you can.

Draw the as-is container diagram and the key flows using `diagrams.md`.

## 3. Explain why it looks this way

Decision archaeology: for each major structural choice, say the most likely reason (for example "one
database for everything, probably because it started as a prototype"), what it buys today, and what it
costs. Label guesses as guesses.

## 4. Find risks

Rank by severity (impact times likelihood) and give evidence for each.

- Single points of failure; missing timeouts, retries without limits, no idempotency on unsafe calls.
- Data risks: no backups or untested restores, no migration discipline, missing constraints, hot keys,
  unbounded tables, queries without indexes.
- Scaling risks: shared state in memory, synchronous chains of calls, N+1 queries, unbounded queues.
- Security risks: missing authorization checks per object, secrets in code, no rate limits, unvalidated
  input, public data stores.
- Operations risks: no SLOs, no alerts on symptoms, no runbooks, deploys without rollback, no staging.
- Cost risks: idle resources, chatty cross-zone traffic, uncontrolled logging.

## 5. Propose incremental changes

Each change has: the problem it fixes (with its risk ID), the trigger or evidence, the steps, the cost,
the rollback, and the order. Prefer strangler routing, expand and contract, and feature flags. Do not
propose a rewrite unless every smaller option has a stated reason it fails.

## 6. Output for these modes

Use the output contract (`output-contract.md`) with these adjustments: section 1 states what was
inspected and what could not be; section 3 is the as-is diagram; add a "Risks" table (ID, risk,
severity, evidence, fix) after the failure table; section 12 holds the ordered improvement plan.
