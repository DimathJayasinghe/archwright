# AI-backed systems

When to read this: a design calls a language model or other hosted model, retrieves documents to ground
answers (retrieval-augmented generation), runs embeddings or vector search, serves model inference, or
needs controls for cost, latency, safety, and quality around those parts.

## Contents
1. Treat the model as a slow, costly, non-deterministic dependency
2. Reference shape
3. Retrieval pipeline
4. Cost and latency control
5. Reliability and fallbacks
6. Safety and security
7. Evaluation and change control
8. Serving your own models
9. What to put in the answer

## 1. Treat the model as a slow, costly, non-deterministic dependency

A model call takes seconds, not milliseconds; it costs money per request; it can return a different answer
to the same input; it can fail, time out, refuse, or return malformed output; the provider can change
behavior or limits. Design around those facts the way you would around any unreliable third-party API,
then add the AI-specific parts: grounding data, evaluation, and safety.

## 2. Reference shape

```text
Client -> API -> auth, quota, request checks -> orchestrator
orchestrator -> (retrieve context) -> (call model) -> (validate output) -> response
side paths: cache, queue for long jobs, audit log, evaluation sampling, human review
```

- Keep prompts, model identifiers, and parameters in versioned configuration, not scattered in code.
- Put a gateway layer in front of model providers: one place for credentials, per-tenant quotas,
  timeouts, retries, fallbacks between models or providers, logging, and cost accounting.
- Stream partial output to the user for long answers; run slow multi-step work as an asynchronous job
  with a status endpoint (see `topic-messaging-and-async.md`).

## 3. Retrieval pipeline

Ingestion: collect documents, clean, split into chunks (size and overlap are tunable, measure them),
compute embeddings, store the vector and the source reference with access-control metadata. Re-run when
documents change; keep a version or hash so you re-embed only what changed.

Query time: embed the question, run similarity search (approximate nearest neighbor index), combine with
keyword search and metadata filters when exact terms matter, optionally re-rank the top results, then build
the prompt from the best chunks with their sources.

Design points:
- Authorization must apply at retrieval time: filter by the caller's permissions before chunks reach the
  prompt. Otherwise the model can leak documents the user may not read.
- The vector index is derived data; the source documents are the source of truth. Plan rebuilds and
  embedding model changes (a new embedding model means a new index).
- Freshness: state how quickly a changed document must appear in answers.
- Citations: return the source of each claim so users can check.
- Chunking and retrieval quality drive answer quality more than prompt wording; measure retrieval alone
  (is the right passage in the top results?).

## 4. Cost and latency control

- Estimate tokens: requests per day x (input tokens + output tokens) x price per token, with the price
  taken from the provider's current pricing page, never from memory. Show the arithmetic by hand,
  with every input labeled as an assumption.
- Levers: smaller models for easy tasks and a larger model for hard ones (routing), shorter prompts,
  retrieval of fewer and better chunks, caching, batching for offline work, output length limits,
  and per-user and per-tenant budgets.
- Caches: exact-match cache for repeated inputs; semantic cache (similar questions) trades hit rate for
  the risk of a wrong cached answer; provider-side prompt caching can cut cost for a long shared prefix.
  State the staleness and correctness risk of each.
- Latency budget: split the time target across retrieval, model call, validation, and network.
  Parallelize independent calls; stream the response; set a hard deadline and a fallback.
- Rate limits at the provider are quotas you must plan for: queue, back off with jitter, spread across
  keys or regions where allowed, and degrade gracefully.

## 5. Reliability and fallbacks

Timeouts on every model call; bounded retries only for transient errors; circuit breaker around a failing
provider; fallback to a second model or provider, a cached answer, a smaller model, or an honest error.
Validate structured output against a schema and repair or retry within a limit. Make side effects triggered
by model output (sending email, writing data, calling tools) idempotent, permission-checked, and, for
high-impact actions, confirmed by a human. Record each request, prompt version, retrieved sources, model,
parameters, and result, with personal data handled per policy, so failures can be reproduced.

## 6. Safety and security

- Prompt injection: text from documents, web pages, emails, and tool results can contain instructions.
  Treat model input from outside your control as untrusted data. Do not let it expand permissions, choose
  tools freely, or exfiltrate data. Separate instructions from data, restrict tools to the minimum, validate
  tool arguments in code, and require confirmation for risky actions.
- Data exposure: decide what may be sent to a provider (personal data, secrets, customer content), check
  the provider's data-use and retention terms, and redact before sending when required.
- Output risk: filter or validate for harmful content, leaked secrets, and unsupported claims; show
  uncertainty and sources; keep a human path for high-stakes decisions.
- Abuse and cost attacks: authentication, per-user quotas, input size limits, and spend caps stop a loop
  or a malicious user from running up the bill.
- Tenant isolation for stored context, conversation history, and indexes.

## 7. Evaluation and change control

Quality is not tested by unit tests alone. Build a small evaluation set of realistic inputs with expected
properties; score retrieval (is the right chunk found?), grounding (is the answer supported by sources?),
format validity, safety, latency, and cost. Run it before changing a prompt, model, chunking, or index, and
sample live traffic for review. Roll out changes behind flags with a canary and a rollback. Track
regressions per model version.

## 8. Serving your own models

Needs accelerators, a serving runtime with batching, model storage and loading time, autoscaling that
accounts for slow startup, queueing, and GPU or accelerator cost. Compare against a hosted API on cost per
request at your volume and on latency, privacy, and control. Self-hosting is licensed by high steady volume,
data residency, or a specialized model; it adds an operations team's worth of work.

## 9. What to put in the answer

Put the model gateway, retrieval path, and cache on the diagram. Include token and cost arithmetic with
sources flagged "verify against the provider's pricing". Add failure rows for provider down, slow, rate
limited, wrong or malformed output, injected instructions, and stale index. Add an evaluation plan and a
revisit trigger on quality, cost per request, and latency.
