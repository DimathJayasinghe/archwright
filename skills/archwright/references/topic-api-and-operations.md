# APIs and operations

When to read this: designing endpoints or events, choosing REST, gRPC, or GraphQL, handling pagination,
errors, versioning, and webhooks, or writing the operations section: SLOs, metrics, alerts, deployment
strategy, runbooks, and cost control.

## Contents
1. API style
2. Resource and endpoint design
3. Pagination, filtering, and limits
4. Errors, idempotency, and retries
5. Versioning and compatibility
6. Real-time and webhooks
7. Observability
8. SLOs and alerts
9. Delivery and rollout
10. Runbooks and incidents
11. Cost control

## 1. API style

| Style | Fits | Watch for |
| - | - | - |
| REST over HTTP and JSON | Public and partner APIs, CRUD, cacheable reads | Chatty clients; over and under fetching |
| gRPC (typed, binary) | Internal service calls, streaming, low latency | Browser support needs a proxy; tooling |
| GraphQL | Many client types needing flexible shapes | Query cost control, caching, authorization per field |
| Event or message contracts | Asynchronous integration | Schema evolution and ordering |
| Backend for frontend | Different client needs (mobile, web) | Another service to own |

Default to REST for external APIs and the simplest internal call style your team already runs.

## 2. Resource and endpoint design

Nouns for resources, HTTP methods for actions, plural collection names, stable identifiers. Use correct
status codes and method semantics (https://www.rfc-editor.org/rfc/rfc9110): GET is safe, PUT and DELETE are
idempotent, POST is not unless you add an idempotency key. Long operations return 202 with a status
resource. Authorize each object. Keep responses stable and documented; publish an OpenAPI description when
the API is public.

## 3. Pagination, filtering, and limits

Use cursor (keyset) pagination for large or changing collections; offset pagination breaks at depth and
under concurrent writes. Cap page size. Filter and sort only on indexed fields. Set maximum request and
response sizes, and per-client rate limits with a documented 429 behavior.

## 4. Errors, idempotency, and retries

Use one error shape with a machine-readable code and a human message (problem details,
https://www.rfc-editor.org/rfc/rfc9457). Separate client errors (4xx; do not retry) from server errors (5xx;
retry with backoff) and overload (429 and 503 with a retry hint). Accept an `Idempotency-Key` header on
unsafe creates; store the key and the result together with the effect (see `topic-messaging-and-async.md`).
Never turn a dependency timeout into a 404.

## 5. Versioning and compatibility

Prefer additive, backward-compatible changes: new optional fields, new endpoints. Remove or change meaning
only through a new version with a deprecation window and usage metrics. Clients must ignore unknown fields.
Version event schemas as well; keep old consumers working during rollout.

## 6. Real-time and webhooks

Polling for tolerable staleness; long polling and server-sent events for server-to-client updates;
WebSockets for two-way low latency. Real-time fan-out needs connection state: use a gateway tier that holds
connections and a pub/sub layer to reach the right node; plan reconnect, resume tokens, and heartbeats.
Outgoing webhooks: sign each payload, retry with backoff, include an event id for deduplication, and expose
delivery logs. Incoming webhooks: verify signatures, respond fast, process asynchronously.

## 7. Observability

Three signals (https://opentelemetry.io/docs/concepts/observability-primer/): metrics for trends and
alerts, logs for detail, traces for request paths across services. Use structured logs with a correlation or
trace id on every line. Instrument the golden signals per service: latency, traffic, errors, saturation
(https://sre.google/sre-book/monitoring-distributed-systems/). Watch metric cardinality (do not label by
user id). Log without secrets or personal data. Add health endpoints that distinguish "alive" from "ready".

## 8. SLOs and alerts

Define SLIs from the user's view (success ratio of requests, latency below a threshold, freshness),
set SLOs with a window, and compute the error budget
(https://sre.google/workbook/implementing-slos/). Alert on symptoms and on fast error-budget burn, not on
every cause metric; page for what needs a human now, ticket for the rest. Each alert links to a runbook.
Add synthetic checks for critical user journeys, and one dashboard per service with the golden signals.

## 9. Delivery and rollout

Automate build, test, and deploy. Test pyramid: many unit tests, fewer integration and contract tests, a
few end-to-end tests (https://martinfowler.com/articles/practical-test-pyramid.html). Roll out with rolling,
blue-green, or canary releases and automated rollback on SLO regression; decouple deploy from release with
feature flags. Database changes follow expand and contract. Track change failure rate and recovery time
(https://dora.dev/). Configuration is code: versioned, reviewed, and promoted across environments.

## 10. Runbooks and incidents

For each alert: what it means, how to confirm, first mitigations (roll back, shed load, fail over, disable
a feature), who to escalate to, and how to verify recovery. Keep an on-call rotation sized to the team,
blameless post-incident reviews, and follow-up items with owners. Name the decisions that can be made
without approval during an incident.

## 11. Cost control

Tag resources by service and environment, set budgets and anomaly alerts, and review the top cost lines
monthly. Common levers: right-size instances, commitments for steady load, spot capacity for interruptible
work, storage lifecycle rules, cache and CDN to cut egress, and lower log and metric volume. Include cost
per request or per user as an operational metric when cost is a constraint.
