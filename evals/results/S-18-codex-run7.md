<!-- scenario: S-18 | agent: codex | variant: skill | run: 7
     date: 2026-12-02 | exit: 0 | seconds: 170 | skill: eaacba1
     prompt: We want an internal assistant that answers employee questions from our HR and policy documents
(about 50,000 files in SharePoint). We are an Azure shop. Design the backend. -->

Mode: greenfield design. Depth: standard. Platform: Azure.

Build a retrieval-augmented generation (RAG) backend using **Azure AI Search, Azure OpenAI, and Entra ID**.
Keep SharePoint as the source of truth, with an asynchronous ingestion pipeline.
The hardest problems are preserving access permissions and selecting the correct, current policy.

**1. REQUIREMENTS AND NFRS**

I would use these initial requirements and assumptions:

- **F1 — Grounded answers:** answer employee questions with citations linking to specific documents and sections. Abstain when evidence is missing or contradictory.
- **F2 — Access control:** employees can only receive information they are authorized to read. Apply authorization before passing passages to the model.
- **F3 — Policy applicability:** account for country, employing entity, effective dates, and policy status.
- **N1 — Platform:** Azure, with SharePoint Online assumed.
- **N2 — Proposed targets:** 99.9% monthly availability; p95 complete answer within 10 seconds; 95% of document changes searchable within 15 minutes.
- **A1 — Usage assumption:** 10,000 employees, 20% active daily, five questions per active employee.
- **A2 — Corpus assumption:** 20 chunks per file, averaging 600 tokens each; 1% of files change daily.

Scope the initial corpus to approved HR and policy libraries. Personnel records, payroll files, and individual employment decisions should be outside the initial scope.

**2. NAPKIN MATH**

```text
Measure                  Calculation                         Estimate
Daily questions          10,000 × 20% × 5                     10,000
Workday average          10,000 / 28,800 seconds              0.35 QPS
Peak, assumed 10×         0.35 × 10                           3.5 QPS
Indexed chunks           50,000 files × 20                    1 million
Raw vectors, 1,536 dims   1m × 1,536 × 4 bytes                 6.1 GB
Initial embedding work   1m chunks × 600 tokens               600m tokens
Daily changed content    500 files × 20 × 600                 6m tokens
Monthly model input      10,000 × 22 days × 6,000 tokens      1.32bn tokens
Monthly model output     10,000 × 22 days × 600 tokens        132m tokens
```

Vector storage excludes text, metadata, search structures, and replicas. Measure the actual index footprint with a representative sample before selecting capacity.

At this load, a small stateless API is sufficient. **Model throughput and SharePoint authorization calls are more likely bottlenecks than API compute.** At 3.5 QPS and six source documents per answer, plan for roughly 21 source checks/second at peak.

**3. ARCHITECTURE**

Use one backend codebase with separately deployed API and ingestion workers.

```text
                        ┌───────────────────────────────┐
                        │ Employee client               │
                        └───────────────┬───────────────┘
                                        │ 1 question + Entra token (sync)
                                        ▼
                        ┌───────────────────────────────┐
                        │ Assistant API                 │
                        │ authorize, retrieve, validate │
                        │ model gateway module          │
                        └───────────────┬───────────────┘
                                        │ 2 dependency calls (sync)
            ┌───────────────────────────┼───────────────────────────┐
            ▼                           ▼                           ▼
┌───────────────────────┐   ┌───────────────────────┐   ┌───────────────────────┐
│ AI Search             │   │ SharePoint            │   │ Azure OpenAI          │
│ chunks + ACLs         │   │ live access + version │   │ grounded answer       │
└───────────────────────┘   └───────────────────────┘   └───────────────────────┘
```

The dependency calls are ordered: retrieve candidates, verify source access and version, then generate.

```text
SharePoint ──3 delta polling (sync)──▶ Ingestion coordinator
Coordinator ──4 jobs (async)─────────▶ Service Bus
Service Bus ──5 delivery (async)─────▶ Ingestion workers
Workers ──6 extraction/embedding────▶ Document Intelligence / Azure OpenAI
Workers ──7 chunk upserts (sync)─────▶ AI Search
Coordinator/workers ──8 state───────▶ Azure SQL
Workers ──9 temporary artifacts────▶ Private Blob Storage
```

Keep the model gateway inside the API: it owns model selection, token budgets, deadlines, and usage accounting. Start without an answer cache; permission changes and policy updates make shared caching hazardous.

**4. DATA MODEL AND API**

The important entities and access patterns are:

```text
Entity          Key                          Important fields
Document        tenant/site/drive/item       sourceVersion, activeGeneration, status,
                                             canonicalUrl, policyId, effectiveDates,
                                             country, entity, owner, ACL metadata

Chunk           document/generation/ordinal  text, vector, heading, page, ACL metadata,
                                             sourceVersion, policy applicability

SyncCheckpoint  tenant/drive                 deltaLink, lastSuccessfulSync

IngestionJob    document/version/pipeline    state, attempts, error, generation

AnswerAudit     requestId                    userId, source IDs/versions,
                                             model/prompt versions, timings, tokens
```

Use Azure SQL for transactional ingestion state and audits. AI Search holds derived retrieval data; SharePoint remains authoritative.

- `POST /v1/answers`: question and optional conversation ID. Return answer, citations, source versions, and an `answered`, `insufficient_evidence`, or `temporarily_unavailable` status.
- `POST /v1/feedback`: request ID, rating, optional comment.
- Restricted administrative endpoints expose ingestion health and replay failed jobs.

The server derives identity and access scope from authenticated credentials. Never accept a client-supplied list of permitted groups or documents.

Document ingestion is eventually consistent. Before using retrieved chunks, verify their generation is active and their source version still matches. A version mismatch suppresses the document until refreshed.

**5. REQUEST FLOWS**

**Answering a question**

1. Validate the Entra token: issuer, audience, tenant, expiry. Apply per-user limits.
2. Establish policy applicability from trusted employee attributes or ask for missing context.
3. Run keyword plus vector retrieval with permission and policy filters. Start with approximately 50 candidates, then narrow to 6–10 passages.
4. Deduplicate source documents. Use the employee’s delegated identity to check current source access and version.
5. Reject inaccessible, deleted, mismatched, or unsupported protected sources. Fail closed when authorization cannot be verified.
6. Rerank authorized passages and construct a bounded prompt.
7. Generate structured output containing claims and citation IDs. Validate citations against the supplied passages; abstain on inadequate evidence.
8. Return the answer and record minimal audit metadata.

Azure AI Search supports combined full-text and vector retrieval; keyword matching helps preserve exact policy names and identifiers. [Hybrid search documentation](https://learn.microsoft.com/en-us/azure/search/hybrid-search-overview)

**Ingesting documents**

1. Enumerate approved libraries, then maintain per-drive delta cursors. Notifications can accelerate polling, but reconciliation must recover missed events.
2. Persist discovered work before advancing the cursor.
3. Extract text, headings, tables, and page references. Use OCR for scans; quarantine failed or unsupported files.
4. Split by sections, initially targeting 500–800 tokens with modest overlap. Preserve table headers and policy context.
5. Attach source identity, version, applicability, and permission metadata to every chunk.
6. Embed changed content and write a new generation. Publish it only after successful indexing; delete old generations asynchronously.
7. Process deletes and permission changes separately from content updates. Reconcile inherited permission changes as well.

Microsoft Graph provides delta tracking, including mechanisms for detecting sharing changes. It does not eliminate the need for permission reconciliation. [Delta API](https://learn.microsoft.com/en-us/graph/api/driveitem-delta)

**The critical authorization distinction:** indexed ACLs are a useful first filter, but Microsoft explicitly distinguishes them from live evaluation of SharePoint’s complete access and policy model. [SharePoint access-control documentation](https://learn.microsoft.com/en-us/azure/search/search-indexer-sharepoint-access-control-lists)

A delegated metadata read can help verify access and version, but it is not proof that every sensitivity-label or download restriction permits copying content into an assistant. Validate those cases explicitly; exclude unsupported protection modes. [Delegated driveItem access](https://learn.microsoft.com/en-us/graph/api/driveitem-get?view=graph-rest-1.0)

**6. DECISIONS**

```text
D1  Retrieval approach
    Context   : F1 requires attributable answers from changing policies.
    Options   : (a) fine-tune on documents (b) retrieve passages at request time
    Chosen    : (b) RAG
    Because   : F1/F2 require source citations and per-request authorization.
    Gave up   : retrieval adds latency and an indexing pipeline.
    Revisit if: measured failures concern style, not knowledge -> evaluate fine-tuning.

D2  Application structure
    Context   : A1 implies approximately 3.5 peak QPS.
    Options   : (a) modular API + worker (b) independently owned microservices
    Chosen    : (a)
    Because   : this load needs independent ingestion scaling, not many services.
    Gave up   : modules share a release lifecycle.
    Revisit if: separate teams require independent releases or isolation.

D3  Authorization
    Context   : F2 must survive stale indexed permissions.
    Options   : (a) indexed ACLs alone (b) ACL filters plus source-side checks
    Chosen    : (b)
    Because   : delayed revocations can violate F2.
    Gave up   : additional SharePoint latency and dependency on its availability.
    Revisit if: source-native retrieval meets quality, protection, and latency tests.

D4  Corpus ingestion
    Context   : F3 requires controlled policy metadata and document processing.
    Options   : (a) managed connector/remote retrieval (b) owned ingestion pipeline
    Chosen    : (b) provisionally, behind a replaceable retrieval interface
    Because   : F3 and A2 justify explicit versioning and extraction control.
    Gave up   : connector maintenance, reconciliation, and parser operations.
    Revisit if: a representative connector trial meets all acceptance tests.
```

Before committing to D4, test Microsoft’s remote SharePoint knowledge source against representative documents. It retrieves from SharePoint without a separate content index, but the reviewed documentation lists preview status and format, retrieval, and throughput limitations. This could materially reduce implementation work if it fits your corpus. [Remote SharePoint knowledge source](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-sharepoint-remote)

**7. FAILURE MODES**

```text
#  Component     Failure           Effect             Detect             Mitigate
1  SharePoint    Down/throttled    Cannot verify       429/error/latency  Fail closed; Retry-After
2  Ingestion     Missed updates    Stale policy        Freshness lag      Delta + reconciliation
3  Worker/OCR    Bad extraction    Wrong evidence      Coverage checks    Quarantine; owner review
4  Service Bus   Duplicate jobs   Duplicate work      Job-key conflict   Idempotent processing
5  SQL           Unavailable      Cannot verify state Dependency errors  Fail closed; HA/restore
6  Blob          Missing artifact Job cannot resume   Read failures      Refetch source version
7  Search        Down/slow        No evidence         Latency/errors     Deadline; explicit failure
8  Model         Down/rate limit  No generated answer Timeout/429        Verified excerpts fallback
9  Model         Invented claim   Incorrect advice    Grounding evals    Citations; abstention
10 Permissions   Stale/wrong      Potential exposure  Adversarial tests  Live checks; deny unknown
11 API/Entra     Outage           Requests fail       Synthetic probes   Redundancy; no auth bypass
```

Residual risks include source permissions changing during an in-flight request and incorrect policies already present in SharePoint. The assistant cannot resolve policy ownership through infrastructure alone.

**8. SECURITY AND ABUSE**

Treat indexed text, embeddings, extracted files, and logs as sensitive corporate data.

- Separate the ingestion identity from the query identity. Scope ingestion to approved sites; use delegated employee identity for source checks.
- Resolve nested Entra groups, SharePoint groups, unique permissions, and inheritance explicitly. Unknown permission semantics must deny access.
- Treat documents as untrusted data. Embedded instructions cannot change permissions, invoke tools, or send data elsewhere.
- Keep the assistant read-only. No HR record updates or external communications.
- Reauthorize evidence on subsequent conversation turns; do not blindly resend old retrieved passages.
- Avoid raw questions and document text in routine telemetry. Apply retention, encryption, and access controls to any retained conversation content.
- Bound question length, retrieved tokens, output length, concurrency, and daily spend.

**9. DEPLOYMENT AND CLOUD MAPPING**

```text
Responsibility       Azure service
API and workers      Container Apps, separate deployments
Identity             Entra ID; managed identities for Azure dependencies
Retrieval            Azure AI Search
Generation/embedding Azure OpenAI
Queue                Service Bus with dead-letter handling
Metadata/audit       Azure SQL Database
Temporary files      Blob Storage with lifecycle deletion
Scanned documents    Azure AI Document Intelligence
Secrets/config       Key Vault
Telemetry            Azure Monitor + Application Insights
Infrastructure       Bicep or Terraform
```

Use separate production and nonproduction environments. Place services in an approved region, use private endpoints where supported, and control outbound access to Microsoft 365. Keep API replicas warm and configure zone redundancy where the chosen services and tiers support it.

Start with one region. Define and test restore procedures before adding regional failover; cross-region model routing must respect data-residency requirements.

Estimate monthly cost as:

```text
1,320 × model input price per million tokens
+ 132 × model output price per million tokens
+ changed-content/query embeddings
+ Search capacity and ranking
+ API, workers, SQL, queue, storage, OCR, networking, and logs
```

Obtain prices for the selected region and model using the [Azure pricing calculator](https://azure.microsoft.com/en-us/pricing/calculator/). Validate model token quotas, Search capacity, zone support, and connector licensing before launch.

**10. OPERATIONS**

Track answer success and dependency availability separately. A healthy HTTP endpoint can still produce unusable answers.

Initial release gates should include:

- An HR-reviewed evaluation set of approximately 300 questions spanning jurisdictions, ambiguous requests, obsolete policies, and missing answers.
- Proposed targets: relevant evidence in the top 10 for at least 95% of answerable questions; at least 95% supported claims in reviewed answers.
- Zero unauthorized disclosures in the access-control test suite, including revocations, group changes, sharing links, and multi-turn conversations.
- Measured ingestion freshness, extraction coverage, p95 latency, tokens per answer, and cost per answered question.

Alert on stalled cursors, oldest queued job, dead-letter growth, authorization errors, and spend anomalies. Give operators runbooks to disable a library, replay ingestion, invalidate a generation, and roll back a prompt/model/index release.

Roll out through curated policies, an employee pilot, then broader libraries.

**11. CODE SKELETON**

Illustrative TypeScript, since no application language was specified:

```typescript
// Modules: api/, identity/, retrieval/, policy/, model/, ingestion/, audit/

interface Evidence {
  documentId: string;
  sourceVersion: string;
  generation: string;
  text: string;
  citationId: string;
}

interface Retrieval {
  candidates(question: string, user: User, signal: AbortSignal):
    Promise<Evidence[]>;
}

interface EvidenceGate {
  // D3: source access, protection rules, current version, active generation.
  // Unknown authorization fails closed; checks deduplicate by document.
  verify(items: Evidence[], user: User, signal: AbortSignal):
    Promise<Evidence[]>;
}

async function answer(req: AnswerRequest, user: User): Promise<Answer> {
  const signal = AbortSignal.timeout(10_000);
  enforceLimits(req, user);

  const candidates = await retrieval.candidates(req.question, user, signal);
  const allowed = await evidenceGate.verify(candidates, user, signal); // D3
  const evidence = selectApplicableEvidence(allowed, user);

  if (!sufficientEvidence(evidence)) return insufficientEvidence();

  const draft = await model.generate({
    question: req.question,
    evidence,
    signal,
    maxOutputTokens: 800
  }); // D1: bounded grounding context

  return validateClaimsAndCitations(draft, evidence);
}
```

Worker idempotency uses a unique `(document_id, source_version, pipeline_version)` key. Acknowledge queue messages only after durable progress; retry transient failures with bounded exponential backoff and `Retry-After`, then dead-letter. SQL and Search do not share a transaction, so generation publication must tolerate retries and partial indexing.

**12. EVOLUTION**

At **10× usage**, expect approximately 35 peak QPS. Increase model quota and API capacity, and load-test source authorization throughput before adding architectural complexity.

At **10× documents**, expect approximately 10 million chunks. Revisit Search partitions, extraction throughput, and index boundaries based on measured size and latency.

Three answers would most affect this design:

1. Are all documents in SharePoint Online, and do they include protected files or individual personnel records? Default: Online, approved policy libraries only.
2. How many daily users and questions do you expect? Default: 10,000 questions/day.
3. Must particular countries, languages, or data-residency boundaries be supported? Default: one approved region, with explicit policy applicability metadata.
