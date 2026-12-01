# Testing strategy for backend systems

When to read this: a design needs a test plan, a release gate, or evidence that it meets its targets;
the user asks how to test a distributed system, an API, a migration, or failure handling; or a review
finds code that is hard to test.

## Contents
1. What testing must prove
2. Layers and their cost
3. Contract tests between services
4. Data and migration tests
5. Load and capacity tests
6. Failure injection
7. Testing in production safely
8. What to put in the answer

## 1. What testing must prove

Tie each test layer to a claim from the requirements: a functional rule (F-numbers), a measurable target
(N-numbers such as p95 latency or availability), or a failure behavior (a row in the failure-mode table).
A test that maps to no claim is optional; a claim with no test is a gap to name.

## 2. Layers and their cost

| Layer | Proves | Speed | Run |
| - | - | - | - |
| Unit | Business rules, edge cases, pure logic | Milliseconds | Every commit |
| Integration | Code with a real database, queue, or cache | Seconds | Every commit |
| Contract | Two services agree on messages and fields | Seconds | Every commit on both sides |
| End-to-end | A few critical user journeys across the whole system | Minutes | Before release, on a schedule |
| Load | Targets hold at expected and peak traffic | Minutes to hours | Before release, after big changes |
| Failure injection | Behavior when parts break | Minutes | Scheduled, in a non-production copy first |

Prefer many fast tests at the bottom and few slow ones at the top. Use real dependencies (containers) for
integration tests of data access; mocks hide the very mistakes (query shape, transaction behavior, schema)
that cause incidents.

## 3. Contract tests between services

Each consumer records what it relies on (fields, status codes, message shapes); the provider verifies it can
meet every consumer's expectations before release. This catches a renamed field before deployment without
running every service together. For asynchronous messages, the schema registry or a versioned schema file
plays the same role: check backward compatibility in the build.

## 4. Data and migration tests

Run migrations on a copy of production-sized data and measure lock time and duration. Test the order of a
rollout: old code with new schema and new code with old schema must both work (expand, migrate, contract).
Test backfills for idempotency (run twice, same result) and for resume after a crash. Test restore from
backup on a schedule; an untested backup is a hope, not a control.

## 5. Load and capacity tests

Model the traffic mix, not one endpoint: read/write ratio, payload sizes, hot keys, and realistic data
volume. Ramp up to the expected peak, then to a multiple of it, and find the first resource to saturate.
Check p95 and p99 against the target, error rate, queue depth, and connection pool use. Compare the result
with the napkin math and update the estimate where they differ. Test with warm and cold caches. Keep load
tests away from shared production dependencies and real third-party services (use stubs or sandboxes).

## 6. Failure injection

For each failure-mode row, write the experiment: what to break (kill an instance, add latency, drop a
dependency, fill a disk, expire a certificate, fail over the database), what the system should do, and how
you will see it (metric, alert, log). Start in a test environment, with a small blast radius and an abort
condition. Include failover drills and a restore drill on a calendar. A fallback that has never run in
anger should be treated as broken.

## 7. Testing in production safely

Feature flags with gradual rollout; canary releases compared against the baseline on error rate and
latency with automatic rollback; shadow traffic for read paths; synthetic checks for key journeys;
dark launches of new data paths with comparison before cutover. Keep test data identifiable and
separate from real customer data.

## 8. What to put in the answer

A short table mapping each claim to a test layer and a gate; the load test plan with its pass criteria taken
from the targets; one failure experiment per high-risk row of the failure table; a migration and restore
check; and what is deliberately not tested, with the reason.
