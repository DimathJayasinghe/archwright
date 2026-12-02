# System blueprint: from communication to each endpoint

When to read this: the user wants the whole system planned end to end, wants one feature designed, or
asks how a specific endpoint or flow should work inside (validation, authorization, transactions,
side effects, errors). Also use it to fill sections 4 and 5 of a standard or deep answer.

## Contents
1. Four zoom levels
2. Communication map
3. Feature design
4. Endpoint card
5. Background job and event handler card
6. Consistency checks across levels
7. Output shape

## 1. Four zoom levels

Plan top down. Each level uses IDs from the one above, so every endpoint traces to a feature and every
feature traces to a requirement.

| Level | Answers | Artifact |
| - | - | - |
| System | Which parts exist and why | Container diagram, decisions (sections 3 and 6) |
| Communication | How parts talk, and what happens when a call fails | Communication map (section 2 below) |
| Feature | What a user capability needs: data, states, endpoints, events, jobs | Feature sheet (section 3) |
| Endpoint or handler | Exactly what one request or message does, in order | Endpoint card (section 4) or job card (section 5) |

For a whole-system request, do all four levels for the two or three most important features and list
the rest by name with their endpoints. For a single feature or endpoint, start at that level and show
only the parts of the higher levels it touches.

## 2. Communication map

One row per edge in the container diagram. Every arrow in the diagram has a row; every row is an
arrow.

```text
#   From -> To       Style  Protocol    Timeout  Retry       Idempotent by    On failure
C1  Web -> API       sync   HTTPS JSON  10 s     client 1x   Idempotency-Key  show error
C2  API -> Database  sync   SQL pool    2 s      none        transaction      503
C3  API -> Queue     async  outbox      -        relay       event id         retry later
C4  Worker -> Email  sync   HTTPS       5 s      3x backoff  message key      DLQ, alert
C5  Payment -> API   async  webhook     -        provider    event id + sig   200 once stored
```

Rules for choosing the style:
- Synchronous when the caller needs the answer to continue and the callee is fast and owned by you.
- Asynchronous (queue or event) when the work is slow, can happen later, fans out to several
  consumers, or calls a third party that can be down.
- Never chain more than two synchronous hops on a user request without a stated latency budget per hop.
- Every cross-process call has a timeout shorter than its caller's; retries only on idempotent calls,
  with backoff and jitter, and a cap.
- Write to the database and publish an event through an outbox, never as two separate writes.
- Webhooks in: verify the signature, store the event id, acknowledge fast, process asynchronously.

Protocol choice: HTTPS with JSON for public and most internal calls; gRPC for high-volume internal calls
between services you own; WebSocket or server-sent events for server push; a queue for work items; a log
or stream for events many consumers replay. State the reason in a decision block when it is not HTTPS.

Keep every row within 100 columns. When a cell is long, continue it on the next line, indented to
the same column, or shorten it and move the detail to the endpoint card.

## 3. Feature design

One sheet per feature. Keep it to what a builder needs.

```text
Feature F2: Book a class
Actors     : member (book, cancel), gym staff (view roster)
Rules      : capacity per class; one booking per member per class; cancel up to 2 h before start
Data       : class(capacity, starts_at_utc, venue_tz), booking(status), UNIQUE(class_id, member_id)
States     : booking pending -> confirmed -> cancelled | attended | no_show
Endpoints  : POST /classes/{id}/bookings, DELETE /bookings/{id}, GET /me/bookings
Events     : booking.confirmed, booking.cancelled (via outbox)
Jobs       : reminder scheduler (24 h before), waitlist promoter (on cancel)
Edge cases : E1 last spot race, E2 duplicate submit, E3 cancel at 1 h 59 min, E4 class moved
Tests      : parallel booking of last spot; retry with same key; cancel boundary; time zone change
```

Derive the endpoints from the actions, the states from the rules, and the events from what other
parts must learn. Draw the state diagram and one sequence diagram per main action
(`diagram-types.md`).

## 4. Endpoint card

One card per important endpoint. Steps are in execution order; mark the transaction boundary.

```text
POST /classes/{id}/bookings                                     feature F2, decision D3
Auth       : member token; member must belong to the class's gym (else 404, not 403)
Input      : path id (uuid); header Idempotency-Key (required); body {} ; max 1 KB
Limits     : 10 requests/min per member; 429 with Retry-After
Steps      : 1 validate input                         -> 400 on bad id or missing key
             2 look up idempotency key; if found, return stored response
             3 BEGIN
             4 lock class row (SELECT ... FOR UPDATE)
             5 reject if class started or cancelled  -> 409 class_closed
             6 reject if booked >= capacity           -> 409 class_full (offer waitlist)
             7 insert booking (unique member+class)   -> 409 already_booked on conflict
             8 increment booked; insert outbox event booking.confirmed
             9 store idempotency key + response
            10 COMMIT
Response   : 201 {booking_id, status, class_starts_at (venue time + zone)}
Side effects: after commit only, via outbox: confirmation email, roster update
Errors     : 400 invalid, 401 no token, 404 unknown or other gym, 409 as above, 429,
             503 on database timeout
Retry safe : yes, by Idempotency-Key (kept 24 h)
Budget     : p95 < 300 ms; DB time < 50 ms
Observe    : log booking_id, class_id, outcome code; metric bookings{outcome}; trace span per step
```

Rules: validate and authorize before any write; do reads that decide a write inside the same
transaction with a lock or a conditional update; no network call to a third party inside a
transaction; side effects only after commit, through the outbox; every error has a code the client
can act on; say what a retry does.

## 5. Background job and event handler card

```text
Handler: reminder sender (consumes reminder.due)                feature F6, decision D5
Trigger    : scheduler every minute selects reminders due in the next 5 min, enqueues each once
Steps      : 1 load booking; skip if cancelled or class moved (record reason)
             2 claim send: insert (booking_id, kind) into sent_log; skip on unique conflict
             3 call email provider with message key = booking_id + kind
             4 mark sent; on provider 4xx mark failed, no retry; on 5xx or timeout, retry
Retries    : 3 with backoff and jitter, then dead-letter queue and alert
Ordering   : not required; each message is independent
Concurrency: any number of workers; correctness comes from the unique claim in step 2
Late work  : if more than 2 h late, skip and record (a reminder after the class is worse than none)
```

## 6. Consistency checks across levels

Before presenting, check:
- Every feature maps to a requirement (F, N) and has at least one endpoint or job.
- Every endpoint appears in a feature sheet and its calls appear in the communication map.
- Every async edge has an idempotency key, a retry policy, and a dead-letter path.
- Every state change in a state diagram is caused by exactly one endpoint, job, or event.
- Every edge case in the feature sheets has a handling step in a card or a test.

## 7. Output shape

In a twelve-section answer: the communication map goes in section 3 under the diagram; feature sheets
and endpoint cards go in section 4; sequence and state diagrams in section 5. For a single-feature
request ("design the booking feature", "how should this endpoint work"), use mode "Feature design":
context and the requirements it serves, the feature sheet, a state diagram if there is a lifecycle,
one sequence diagram per main action, endpoint and job cards, edge cases, decisions, and tests. When
writing files, put each feature sheet in `features/<feature>.md` inside the architecture docs folder (see
`design-docs.md`).
