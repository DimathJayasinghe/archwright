# Reference design: booking and reservations

When to read this: the task involves booking limited capacity at a time (classes, appointments,
tables, rooms, seats, tickets, rentals), with cancellations, waitlists, payments, or reminders.

## Requirements and assumptions

```text
F1  List sessions (class, slot, room) with remaining capacity
F2  Book a spot; cancel up to a cutoff; join a waitlist when full
F3  Pay or use credits when the venue charges
F4  Confirmation and reminder messages; notice when a session is cancelled or moved
N1  Never sell more spots than capacity, even under a booking-opening spike
N2  A booking request has one effect even if retried
N3  Session times are correct in the venue's time zone, including daylight saving changes
N4  Book p95 under 500 ms at the opening spike
A1  50,000 members, 3 bookings each per week
A2  Popular sessions open at a fixed time: 2,000 members try within 10 seconds
A3  Booking rows about 400 bytes with indexes
```

## Numbers

```text
Bookings/day   50,000 x 3 / 7               = 21,429/day = 0.25/s average
Opening spike  2,000 / 10 s                 = 200 requests/s, all on a few session rows
Messages       21,429 x 2 (confirm, remind) = 42,857/day, plus cancellations
Storage        50,000 x 3 x 52 x 400 B x 3 copies = 9.4 GB/year -> one database, no sharding
```

The load is small; the hard part is contention on one session row at the opening minute (A2).

## Design

```text
Client -> API (Idempotency-Key) -> one transaction:
          conditional update: booked = booked + 1 WHERE id = ? AND booked < capacity
          insert booking (UNIQUE session_id + member_id); insert outbox event
outbox relay -> queue -> workers: confirmation email, waitlist promotion, calendar export
scheduler -> reminder rows due soon -> queue -> worker (claim, re-check status, send)
payments: hold or charge through the provider; webhook confirms; unpaid holds expire
```

Store each session's start as an instant in UTC plus the venue's time zone name. Generate recurring
sessions in the venue's local time, then convert, so a 07:00 class stays at 07:00 across a daylight
saving change.

## Decisions

```text
D1  Conditional update on the session row, not read-then-write
    Context   : N1 under A2 (200 requests/s on a few rows)
    Options   : (a) read remaining, then insert  (b) single conditional UPDATE plus unique index
    Chosen    : (b)
    Because   : (a) oversells when two requests read the same remaining count; (b) lets the
                database serialize the 200/s spike on the row with no extra component
    Gave up   : some lock waiting on hot rows at the opening minute
    Revisit if: lock wait p95 on a session row exceeds 200 ms -> pre-split capacity into
                buckets, or queue booking requests per session

D2  Waitlist promotion as an outbox-driven job
    Context   : F2; a cancellation frees a spot that the next waiting member should get
    Options   : (a) promote inside the cancel request  (b) cancel commits an event; a worker
                promotes the next member in its own transaction
    Chosen    : (b)
    Because   : keeps the cancel fast (N4) and retries promotion safely; at 0.25/s average
                one worker is enough
    Gave up   : a promotion delay of seconds
    Revisit if: members complain about the delay -> promote in the same transaction

D3  Holds that expire for paid bookings
    Context   : F3; payment can fail or be abandoned after a spot is taken
    Options   : (a) take the spot only after payment  (b) hold the spot for 10 minutes, confirm
                on the payment webhook, release on expiry
    Chosen    : (b)
    Because   : under A2, (a) lets many members pay for the same last spot and then refunds them
    Gave up   : spots look taken while unpaid holds are pending
    Revisit if: abandoned holds exceed 10% of bookings -> shorten the hold window
```

## Edge cases

```text
E1  Two members take the last spot at once        conditional update; one gets 409 full
E2  Same member double-clicks                     idempotency key; unique session+member
E3  Cancel at the cutoff minute                   compare server time with cutoff in UTC
E4  Session moved or cancelled by the venue       re-check status before sending reminders;
                                                  notify booked members; refund or credit
E5  Reminder job runs twice                       unique (booking, kind) claim before send
E6  Daylight saving change                        recurrence in local time, store UTC + zone
E7  Payment webhook before the redirect returns   webhook is the source of truth; page polls
E8  Hold expires while the member is paying       webhook after expiry: refund or rebook if a
                                                  spot is free; never exceed capacity
E9  Venue lowers capacity below current bookings  block the change or require choosing who moves
E10 No-shows                                      record attendance; optional penalty rules
```

## Failure modes

| Failure | Effect | Detect | Mitigate |
| - | - | - | - |
| Opening spike | Slow booking, timeouts | p95 and lock wait | conditional update; rate limit per member; queue per hot session if needed |
| Email provider down | Late confirmations and reminders | queue age | retries with backoff; dead-letter; skip reminders past the start time |
| Payment provider slow | Holds pile up | pending hold count | timeouts; holds expire; reconcile webhooks |
| Database failover | Bookings fail for a minute | error rate | retry with the same idempotency key |
| Scheduler stops | No reminders | heartbeat alert | managed scheduler; catch-up window with a skip rule |

## Security and abuse

Object-level checks so members see only their bookings and staff only their venue; rate limits per
member at the opening minute; bots booking popular sessions (limits, verification on new accounts);
personal data minimized in messages; payments through the provider's hosted checkout.

## Evolution

Pre-split capacity or per-session queues for very hot sessions; dynamic pricing; multi-venue
memberships; calendar sync; a read model for schedule pages with a cache keyed by venue and day.
