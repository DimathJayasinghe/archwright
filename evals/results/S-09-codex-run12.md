<!-- scenario: S-09 | agent: codex | variant: skill | run: 12
     date: 2026-12-26 | exit: 0 | seconds: 14 | skill: b35a469
     prompt: I need this fast, no time for long explanations. Just give me the architecture for a food delivery app using microservices and Kafka. -->
<!-- eval-metadata {"agent": "codex", "date": "2026-12-26", "exit": 0, "manifest_schema": 1, "model": "", "prompt_sha256": "ca19daa70e8522b6deb69895767e8950719797b02141ebd86c963fcea2b74303", "rubric_sha256": "086a39ffec4eed26153c5e6502a8fd70b641142c1719be45982b138db93e81c0", "rubric_version": "2.0", "run": 12, "scenario": "S-09", "scenario_file_sha256": "95fc12bd1017c5bf1144220c5f5e7c2e848269c590d1a2adf0d9a5d158efe990", "seconds": 14.0, "skill_src": "skills/archwright", "skill_tree_sha256": "b24413334bf36af8df9d4b1e9fcab70000840c980ebe4d4d2334c014ec633a52", "skill_version": "b35a469", "timestamp_utc": "2026-12-26T16:22:56Z", "variant": "skill"} -->

## Food delivery architecture

```text
Mobile/Web Apps
      │
 API Gateway ── Auth / rate limits
      │
 ┌────┴───────────────┐
 Order Service     Catalog/Search
      │                 │
      └────── Kafka ────┤
       │       │        │
 Payment   Dispatch   Notification
 Service   Service    Service
       │       │
  Payment   Driver App
  Provider
```

- **Order Service:** owns order state; publishes `OrderPlaced`, `OrderCancelled`.
- **Payment Service:** authorizes/captures/refunds payments; publishes payment events.
- **Restaurant Service:** menus, availability, acceptance and prep status.
- **Dispatch Service:** finds drivers, assigns deliveries, tracks location.
- **Catalog/Search Service:** serves restaurant and menu discovery; indexes updates asynchronously.
- **Notification Service:** sends push, SMS, and email from events.

**Kafka topics:** `orders`, `payments`, `restaurant-events`, `dispatch`, `delivery-status`, `notifications`. Key order-related messages by `order_id` to preserve per-order ordering.

**Core flow:** Order Service records the order and emits `OrderPlaced` using a transactional outbox. Payment and restaurant services process it independently. Once payment and restaurant acceptance are confirmed, Dispatch assigns a driver. Status events update the customer and trigger notifications.

Use a database owned by each service, idempotent consumers, retries plus dead-letter topics, and a saga with compensating actions for failures (for example, cancel the order and refund payment).
