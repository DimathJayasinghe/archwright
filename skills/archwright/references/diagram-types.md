# Diagram types: which view answers which question

When to read this: the answer or a design document needs more than the main architecture diagram, such
as a context view, request sequence, activity flow, state machine, data model, deployment view, or
rollout timeline; or the user asks for a specific diagram type. Drawing rules (width, characters,
alignment) are in `diagrams.md`.

## Contents
1. Pick the view from the question
2. Context
3. Container
4. Sequence
5. Activity
6. State machine
7. Entity relationship
8. Deployment
9. Rollout timeline
10. Text first, Mermaid second

## 1. Pick the view from the question

| Question the reader has | Diagram | Draw it when |
| - | - | - |
| Who uses the system and what does it talk to? | Context | Always in a design document |
| What are the deployable parts and stores? | Container | Always (this is section 3 of an answer) |
| What happens, in order, for one request? | Sequence | For each main path and any tricky async flow |
| What steps and decisions does a process take? | Activity | Business workflows, sagas, jobs with branches |
| Which states can one object be in? | State machine | Orders, bookings, payments, documents with a lifecycle |
| How is the data related? | Entity relationship | Section 4 of an answer when there are three or more entities |
| Where does each part run? | Deployment | Production plans and cloud mappings |
| In what order do we ship? | Rollout timeline | Go-live and migration plans |

Draw only the views the reader needs. Each view answers one question; do not merge two into one picture.

## 2. Context

```text
[Member] --books classes--> (Booking system) --sends email--> [Email provider]
[Gym staff] --manages classes--> (Booking system) --charges--> [Payment provider]
```

People and external systems in square brackets; the system in parentheses.

## 3. Container

Use `python3 scripts/diagram.py stack`, or without Python the patterns in `diagrams.md`.

## 4. Sequence

Participants across the top; one message per row; solid arrows for calls, dashed for replies; number
the steps to match the container diagram.

```text
Member               API                Database              Email worker
   │── 1 POST /book ─▶│                     │                       │
   │                  │── 2 lock class row ▶│                       │
   │                  │◀╌ seats left = 1 ╌╌╌│                       │
   │                  │── 3 insert booking ▶│                       │
   │◀╌ 201 booked ╌╌╌╌│                     │                       │
   │                  │── 4 outbox event (async) ──────────────────▶│
```

## 5. Activity

Steps top to bottom; decisions as `<question?>` with labeled branches; parallel work marked `[parallel]`.

```text
start
  │
  ▼
receive booking request
  │
  ▼
<seat available?> ──no──▶ add to waitlist ──▶ end
  │ yes
  ▼
reserve seat (one transaction)
  │
  ▼
[parallel] send confirmation email  |  update class count
  │
  ▼
end
```

## 6. State machine

List states and the events that move between them; name guards in brackets. Every state must have a
way out or be marked final.

```text
pending   --payment ok-------------> confirmed
pending   --payment failed---------> cancelled (final)
confirmed --member cancels [>2h before]--> cancelled (final)
confirmed --class starts-----------> attended | no_show (final)
```

## 7. Entity relationship

```text
gym 1──* class 1──* booking *──1 member
class: id, gym_id, starts_at_utc, venue_tz, capacity
booking: id, class_id, member_id, status   UNIQUE(class_id, member_id)
```

## 8. Deployment

Show regions, zones, network boundaries, and managed services, with the trust boundary as a dashed line.

```text
Region A
╌╌ public ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
  CDN + WAF ──▶ load balancer
╌╌ private ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
  zone 1: API x2, worker x1      zone 2: API x2, worker x1
  managed PostgreSQL: primary (zone 1), standby (zone 2)
  object storage (regional), secrets manager, queue
```

## 9. Rollout timeline

```text
Week  1    2    3    4    5    6
      ├────┤                        foundations: accounts, network, pipeline
           ├─────────┤              staging + readiness gates
                     ├────┤         private production
                          ├────┤    limited launch (10% of gyms)
                               ├──  general availability
```

## 10. Text first, Mermaid second

In the terminal, the text form always comes first. In a markdown file written to the repository, add a
Mermaid block after the text form, because code hosts render it. Equivalents:

```mermaid
sequenceDiagram
  participant M as Member
  participant A as API
  participant D as Database
  M->>A: 1 POST /book
  A->>D: 2 lock class row
  D-->>A: seats left = 1
  A->>D: 3 insert booking
  A-->>M: 201 booked
```

```mermaid
stateDiagram-v2
  [*] --> pending
  pending --> confirmed: payment ok
  pending --> cancelled: payment failed
  confirmed --> cancelled: member cancels (more than 2h before)
  confirmed --> attended: class starts
  confirmed --> no_show: class starts
```

Other Mermaid types: `flowchart TD` for activity and container views, `erDiagram` for data models, and
`gantt` for rollout timelines. Keep the labels and step numbers identical in both forms.
