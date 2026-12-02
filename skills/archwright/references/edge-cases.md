# Edge cases: the senior architect's pass

When to read this: every standard or deep design, every production plan, and every review. Use it after
the happy path is drawn, to find the cases that cause incidents. Pick the categories that apply, list the
concrete cases for this system, and say how the design handles each one.

## Contents
1. How to run the pass
2. Data and state
3. Concurrency and ordering
4. Time and dates
5. Input and content
6. Identity and access
7. Money and quantities
8. Network and dependencies
9. Scale and load shape
10. Operations and change
11. Region, legal, and people
12. Output format

## 1. How to run the pass

For each main flow, ask: what if it happens twice, out of order, halfway, too late, too much, from the
wrong person, or while something else changes the same data? Write the specific case ("two members book
the last spot in the same second"), not the category. Each case gets a handling and, where it matters, a
test. Rank by likelihood times impact; show the top ten in the answer and keep the rest as a list.

## 2. Data and state

- Empty, missing, or null where the code expects a value; first-ever record; last record deleted.
- Very large: one user with a million rows, a 5 GB upload, a 10,000-item cart, a hot key.
- Partial writes after a crash; orphaned children; dangling references after a delete.
- Schema change while old and new code run together; old messages read by new consumers.
- Backups that restore but miss files or derived indexes; soft-deleted rows reappearing.

## 3. Concurrency and ordering

- Two writers update the same row (lost update); the last unit of stock or seat sold twice.
- A retry after a timeout repeats a side effect (double charge, double email).
- Events arrive out of order, twice, or never; a consumer crashes after acting and before acknowledging.
- A cache refill races with an update and stores stale data.
- A scheduled job runs on two instances at once, or overlaps its own previous run.

## 4. Time and dates

- Time zones of users, venues, and servers differ; store instants in UTC and the zone separately.
- Daylight saving: a local time that happens twice or not at all; a recurring 02:30 event.
- Clock skew between machines; token expiry and ordering by timestamp across hosts.
- Month ends, leap days, leap seconds in some systems, end-of-year rollovers, week starts by locale.
- Reminders scheduled before a change of time or a cancellation; jobs delayed past their useful time.

## 5. Input and content

- Unicode: emoji, right-to-left text, combining characters, very long names, homoglyphs.
- Injection in every interpreter: SQL, shell, HTML, templates, log lines, CSV formulas, prompts to models.
- Files: wrong type behind a right extension, decompression bombs, huge images, metadata with location.
- Pagination with changing data; cursors after deletes; limits and offsets at the end of the list.
- Numbers: negatives, zero, overflow, floating-point rounding, locale decimal separators.

## 6. Identity and access

- A user reads or changes another user's object by guessing an ID.
- Permissions change during a session; a removed member keeps a valid token.
- Account merge, email change, deleted account with data still referenced.
- Shared devices, stolen sessions, password reset abuse, enumeration through error messages.
- Service accounts with broader rights than the feature needs.
- Mass assignment: a client sends fields it must not set (role, owner, price); bind only allowed
  fields.
- Confused deputy: a service with broad rights acts on a user's request without checking that user's
  rights to the target.

## 7. Money and quantities

- Rounding and currency: integer minor units, no mixing of currencies, tax and refund rounding.
- Partial refunds, chargebacks, payment succeeded but the callback failed, callback before redirect.
- Inventory or capacity going negative; holds that never release; promo codes used twice.
- Reconciliation against the provider when records disagree.

## 8. Network and dependencies

- Dependency slow (worse than down): timeouts, bounded retries with jitter, circuit breaker, fallback.
- Dependency returns success with wrong data, or a new error shape after its upgrade.
- Rate limits and quotas at providers (email, payments, maps, model APIs).
- Email bounces, spam complaints, and invalid addresses: process provider feedback, suppress the
  address, stop retrying, and tell the sender or the owning workflow (for example, a gift that
  cannot be delivered).
- DNS or certificate expiry; a region of a provider degraded; webhooks delivered twice or late.
- Connection pool exhaustion when many instances or functions start at once.

## 9. Scale and load shape

- Launch spike, marketing email, the hour classes open for booking, the end-of-month report.
- One tenant much larger than the rest; one celebrity object; thundering herd after a cache flush.
- Slow growth that crosses a limit silently: table size, index size, disk, log volume, quota.
- Bots and scrapers; abuse of free tiers; a client stuck in a retry loop.

## 10. Operations and change

- Deploy during peak; a migration that locks a big table; a config flag flipped in one region only.
- Rollback when the database schema already moved forward.
- Secrets rotated while instances run; certificates renewed; dependency with a security patch.
- Alert fatigue hides a real alert; the on-call person cannot reach the dashboards during an outage.

## 11. Region, legal, and people

- Data residency, deletion requests across backups and analytics, retention limits.
- Accessibility and localization of messages and emails.
- Support staff needing safe, audited access to user data.
- The one person who knows the system is away.

## 12. Output format

```text
#   Edge case                                   Handling                          Test
E1  Two members book the last spot together     Row lock or conditional update     Parallel booking test
E2  Reminder job runs twice after a restart     Unique key per class and member    Re-run job in staging
E3  Class at 02:30 on a daylight-saving change  Store UTC + venue zone; validate   Fixed-date unit test
```

Number them E1, E2, and so on, so decisions and the failure table can refer to them. Edge cases
complement the failure-mode table: failures are about components breaking; edge cases are about
correct components meeting unusual inputs, timing, or state.
