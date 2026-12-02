# <System name>: archwright design

Mode: <greenfield | review | explain | scale-up | decide | cloud mapping | migration | cost review>.
Depth: <quick | standard | deep>. Scale tier: <prototype | growth | large, with the number>.
Platform: <named cloud or host, or "neutral with three-cloud mapping">.
All numbers are assumptions unless stated.

SUMMARY
- <What is being built, in one line.>
- <The shape of the design, in one line.>
- <The one or two decisions that matter most, by ID.>

Follows: <standards and named patterns this design uses, each tied to a decision or card>

## 1. REQUIREMENTS AND NFRS

```text
 ID  Type   Requirement                           Target or measure
 F1  func   <functional requirement>              <measure>
 N1  avail  <quality requirement>                 <measurable target>
```

Non-goals: <list>.
Assumptions: A1 <...>. A2 <...>. (Every number used later traces to one of these.)

## 2. NAPKIN MATH

```text
 <quantity> : <inputs and arithmetic> = <result>
              -> <what this forces in the design>
```

## 3. ARCHITECTURE (container level)

<Unicode text diagram, at most 100 columns, labeled arrows, numbered steps matching section 5.>

## 4. DATA MODEL AND API

<Entities, keys, indexes, access patterns, consistency per operation, main endpoints or events,
idempotency and error behavior.>

## 5. REQUEST FLOWS

<Sequence diagram for the main read path and main write path; any critical async flow.>

## 6. DECISIONS

<One block per key decision. Copy the shape from decision-block.md.>

## 7. FAILURE MODES

```text
 # Component  Failure  Effect  Detect  Mitigate
```

<Cover down, slow, and wrong data. One row per component and per external dependency. Six columns,
at most 100 wide; wrap long cells inside their column.>

Residual risk: <what can still go wrong after the mitigations, in one line>

## 8. SECURITY AND ABUSE

<Threat and control table tied to trust boundaries; abuse cases.>

## 9. DEPLOYMENT AND CLOUD MAPPING

<Hosting model and why; component-to-service mapping; zones and region; network boundaries;
identity and secrets; cost drivers with an order-of-magnitude estimate; items to verify.>

## 10. OPERATIONS

<SLIs and SLOs, alerts, rollout and migration plan, runbook hooks.>

## 11. CODE SKELETON

<Module layout, interfaces, the critical handler, resilience-critical code, schema. Tag lines
with decision IDs. Mark omitted parts with "..." and say what goes there.>

## 12. EVOLUTION

<What changes at 10x, risks, "revisit when" triggers, open questions.>
