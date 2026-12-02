<!-- scenario: S-18 | agent: codex | variant: skill | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 153 | skill: f17d284
     prompt: We want an internal assistant that answers employee questions from our HR and policy documents
(about 50,000 files in SharePoint). We are an Azure shop. Design the backend. -->

Mode: greenfield design, standard depth. Platform: Azure.

**Build a permission-aware retrieval-augmented generation (RAG) backend:** retrieve relevant policy passages, verify the employee can access them, and generate an answer with citations. Keep SharePoint as the source of truth. The hardest problems are permissions and policy freshness; 50,000 files is a manageable search workload.

I recommend one application codebase, deployed as a query API and an ingestion worker, with Azure AI Search, Azure OpenAI, Azure SQL, Blob Storage, and Service Bus.

**Scope and sizing assumptions**

The backend should:

- **F1:** Answer questions using approved policies, with document links and section/page references.
- **F2:** Enforce employee access before any retrieved content enters the answer-generation prompt.
- **F3:** Distinguish current, expired, future, and superseded policies, including country and employment-group applicability.
- **F4:** Abstain or ask for clarification when evidence is missing or conflicting.

Proposed targets, to validate in a pilot:

- **N1:** Azure hosting and Entra ID authentication.
- **N2:** p95 complete-answer latency below 10 seconds; 99.9% monthly query availability.
- **N3:** 95% of document changes searchable within 15 minutes. Authorization checked against the source at request time.
- **A1:** 10,000 employees, 20% asking five questions per working day.
- **A2:** Average file: 1 MB, 20 chunks, 600 tokens per chunk including overlap.
- **A3:** 1% of files change daily.

Personal employee records, autonomous HR actions, and eligibility determinations are outside the initial scope.

```text
Questions/day       = 10,000 × 20% × 5             = 10,000
Average busy-hour RPS= 10,000 / (8 × 3,600)         ≈ 0.35
Assumed peak        = 10 × average                 ≈ 3.5 RPS
In-flight requests  = 3.5 RPS × 10 seconds         ≈ 35

Source files        = 50,000 × 1 MB                ≈ 50 GB
Search chunks       = 50,000 × 20                  = 1 million
Embedding input     = 1 million × 600              = 600 million tokens
Raw vectors         = 1 million × 1,536 × 4 bytes  ≈ 6.1 GB
Daily changed chunks= 500 × 20                     = 10,000
```

The vector dimension is a sizing assumption, not a model requirement. Text, metadata, vector-index overhead, replicas, and rebuilds add storage. Measure a representative sample before choosing the search tier; reserve capacity for two index generations during migrations.

At this load, model throughput and source authorization calls are more likely bottlenecks than API compute.

**Data and component design**

Use these logical records:

| Record | Key and important fields |
|---|---|
| Document | Tenant + site + drive + item ID; source version/hash, URL, owner, ingestion status |
| Policy metadata | Policy family, jurisdiction, employee audience, approval state, effective dates, supersedes |
| Chunk | Document ID + version + chunk number; text, vector, heading/page, permission metadata |
| Sync state | Source cursor, last successful scan, last permission reconciliation |
| Answer audit | Request/user IDs, source versions, model/prompt versions, outcome, latency, token counts |

Document IDs must survive renames and moves where the source identity permits. URLs are display attributes, not primary keys.

Search is an eventually consistent projection. Azure SQL holds ingestion state and the currently published document generation. Workers publish a generation only after all its chunks are written and verified; the API rejects search hits from other generations.

```text
Employee
   │ 1. HTTPS question + Entra token (sync)
   ▼
Query API — Azure Container Apps
   ├── 2. Filtered hybrid retrieval (sync) ──▶ Azure AI Search
   ├── 3. Access + version check (sync) ─────▶ SharePoint / Graph
   ├── 4. Publication-state lookup (sync) ───▶ Azure SQL
   └── 5. Verified context (sync) ───────────▶ Model gateway → Azure OpenAI
   │
   └── 6. Validated answer + citations (sync) ──▶ Employee

SharePoint / Graph
   │ 7. Incremental discovery (scheduled)
   ▼
Sync worker ── 8. Durable jobs (async) ──▶ Service Bus
                                           │
                                           ▼
                                      Ingestion worker
                                       ├──▶ Blob: staging/extracted content
                                       ├──▶ Azure OpenAI: embeddings
                                       ├──▶ AI Search: versioned chunks
                                       └──▶ SQL: publication state

API and workers ──▶ Azure Monitor / Application Insights
```

No shared answer cache initially: permission changes and policy updates make invalidation more expensive than the likely benefit.

**Ingestion and updates**

Start with an inventory of file formats, permissions, sensitivity labels, duplicates, and authoritative policy owners. Index only approved libraries initially; being readable does not make a document authoritative.

The ingestion flow is:

1. Enumerate approved libraries and persist incremental synchronization cursors.
2. Queue work keyed by document ID and source version.
3. Extract text and structure; use Azure AI Document Intelligence for scans and difficult layouts.
4. Chunk by headings and sections, preserving table headers and page references. Start around 400–800 tokens and tune using retrieval tests.
5. Attach trusted permission and policy metadata to every chunk; embed changed content only.
6. Write the new generation, verify completion, then update its publication pointer.
7. Remove obsolete generations asynchronously.

Microsoft Graph delta supports incremental enumeration and deletion markers. Treat notifications as wake-up signals, with periodic reconciliation as the recovery mechanism. Permission reconciliation must be explicit rather than assumed to follow every content update. [Microsoft Graph delta documentation](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0)

Use at-least-once delivery with idempotent writes. Duplicate jobs do nothing; older jobs cannot replace a newer generation. Failed documents go to a dead-letter queue and appear in an operator dashboard. Deletions create a tombstone before asynchronous cleanup.

**A significant connector decision:** Microsoft now documents a generally available SharePoint indexer, but its permission support has material restrictions, including Conditional Access and some sharing scenarios. Indexed ACLs also lag source changes. Given an enterprise HR corpus, I would default to a controlled Graph/SharePoint ingestion worker until your tenant passes a connector compatibility assessment. Do not disable Conditional Access to accommodate ingestion. [SharePoint indexer](https://learn.microsoft.com/en-us/azure/search/search-how-to-index-sharepoint-online), [permission support and limitations](https://learn.microsoft.com/en-us/azure/search/search-indexer-sharepoint-access-control-lists)

**Answering a question**

1. Validate the Entra token, tenant, employee status, input size, and rate limits. Derive identity server-side.
2. Resolve applicable country and employee category from trusted context, or ask the employee. Do not guess which policy applies.
3. Run keyword plus vector retrieval with permission and policy filters. Start with approximately 30 candidate chunks, then narrow to 6–10 useful passages.
4. Deduplicate source documents and check access using the employee’s delegated identity. Validate the indexed source version as well. A service-account read is not proof of employee access.
5. Discard denied, deleted, changed, or unverifiable sources before generation. Refill retrieval within a bounded deadline; otherwise abstain.
6. Generate a structured answer containing claims and citation IDs, using only the verified passages.
7. Validate citation IDs, source versions, and claim support. Return an answer, clarification request, or explicit abstention.

Application-managed security filters must be applied to every retrieval path; the client cannot supply trusted principals or override filters. Microsoft explicitly distinguishes these filters from authorization itself. [Security filter pattern](https://learn.microsoft.com/en-us/azure/search/search-security-trimming-for-azure-search)

Source checks require a tested authorization contract for your tenant. Protected content that cannot be safely evaluated stays excluded. There is still a small check-to-response race; this is request-time verification, not a transactional guarantee across SharePoint and the assistant.

For policy correctness, use approved effective dates and explicit supersession relationships. “Most recently modified” does not necessarily mean “current policy.” If two authoritative policies conflict, surface the conflict and route the employee to the policy owner.

Return citations with title, SharePoint URL, section/page, and policy effective date. Buffer generated text until validation completes; stream progress events if needed. Revalidate sources on follow-up questions instead of replaying old retrieved text blindly.

**Key decisions and tradeoffs**

```text
D1  RAG
    Context   : F1 and F3 require citations and changing policies.
    Options   : (a) Fine-tune policy knowledge  (b) Retrieve current evidence
    Chosen    : (b)
    Because   : A3 assumes 500 changed files/day; evidence must be replaceable.
    Gave up   : Extra retrieval latency and an ingestion pipeline.
    Revisit if: Style/format failures persist after retrieval succeeds;
                consider fine-tuning behavior, while retaining retrieval.

D2  API plus worker, one codebase
    Context   : A1 gives about 3.5 peak questions/second.
    Options   : (a) Modular application  (b) Independently owned microservices
    Chosen    : (a), with separate API and worker deployments
    Because   : Query and ingestion need separate scaling, not many services.
    Gave up   : Some release independence.
    Revisit if: Separate teams need independent ownership and release cycles.

D3  Custom ingestion
    Context   : F2 and N3 require controlled permissions and freshness.
    Options   : (a) Managed SharePoint indexer  (b) Graph/SharePoint worker
    Chosen    : (b), pending tenant compatibility assessment
    Because   : Unsupported tenant policies cannot be weakened to fit a connector.
    Gave up   : Ownership of extraction, ACL mapping, retries, and reconciliation.
    Revisit if: Managed ingestion passes every tenant permission and freshness test.

D4  Source authorization before generation
    Context   : F2 requires employee-specific access.
    Options   : (a) Indexed ACLs only  (b) ACL filtering plus delegated source checks
    Chosen    : (b)
    Because   : N3 content freshness is insufficient for permission revocation.
    Gave up   : More Graph calls, latency, and dependency-related abstentions.
    Revisit if: A source-native retrieval path proves equivalent access enforcement.
```

**Failure handling and security**

| Failure | Detection | Response |
|---|---|---|
| Graph throttled or unavailable | 429s, latency, authorization failures | Respect retry delay; back off ingestion; fail closed on source checks |
| Search unavailable or slow | Query errors and deadline breaches | Circuit breaker; return temporary unavailability |
| Model unavailable or throttled | Error rate and token quota utilization | Bounded retry; return authorized source links without a generated answer |
| Stale ACL or deleted document | Source authorization/version mismatch | Exclude immediately; schedule repair |
| Wrong or unsupported answer | Citation validation and evaluation failures | Abstain; record a quality issue |
| Poisoned document instructions | Adversarial tests and content inspection | Treat documents as data; give the model no action tools |
| Worker crashes or duplicate jobs | Queue age and generation state | Idempotent retries; dead-letter repeated failures |
| SQL unavailable | Publication lookup errors | Reject unverifiable generations |
| OCR/extraction fails | Coverage and extraction-quality metrics | Quarantine document; expose ingestion gap |

Use separate ingestion and query identities, scoped source access, managed identities where supported, and federated credentials instead of embedded secrets. Keep search and storage inaccessible to employees directly.

Minimize stored question text: HR questions can themselves be sensitive. Log source IDs and operational metadata by default, with explicitly governed retention for sampled conversations. Restrict operational access to extracted documents, embeddings, logs, and backups. Add per-user quotas, context/output limits, and concurrency caps.

**Azure deployment and cost**

Use Container Apps for the API and workers, Service Bus for durable ingestion jobs, Azure SQL for metadata, Blob Storage for staging, AI Search for retrieval, and Azure OpenAI for embeddings and generation. Keep model calls behind a small application module owning deadlines, quotas, model versions, and token accounting.

Deploy into your existing Azure landing zone with separate production and nonproduction subscriptions, private endpoints where supported, controlled outbound access to Microsoft 365, and Key Vault for remaining secrets. Use Bicep or Terraform. Select one approved region initially, with zone resilience where supported; confirm service SKUs, model availability, quotas, residency, and recovery requirements before provisioning.

At 10,000 questions/day and an assumed 6,000 input plus 500 output tokens per answer:

```text
22 working days/month:
Input tokens  = 220,000 × 6,000 = 1.32 billion/month
Output tokens = 220,000 × 500   = 110 million/month

Monthly generation cost =
    1,320 × input price per million tokens
  +   110 × output price per million tokens
```

Add approximately 600 million embedding tokens for the initial load, plus incremental embedding, OCR, search capacity, compute, storage, and logging. Source checks across six documents imply roughly 21 checks/second at the assumed peak, before retries.

I would not quote a defensible monthly dollar total until the model, region, scanned-page count, and measured search footprint are known. These inputs make a pricing-calculator estimate straightforward.

**Validation and delivery**

Build a representative evaluation set before rollout: common questions, country-specific policies, conflicting versions, inaccessible documents, revoked access, deleted files, scans, and injected instructions.

Proposed release gates:

- Zero unauthorized disclosures in the permission test suite.
- At least 90% retrieval recall@10 on answerable evaluation questions.
- At least 95% supported factual claims in reviewed generated answers.
- Latency and freshness targets met under the assumed peak and an ingestion backlog.

Track answer availability separately from abstention rate so the system cannot appear healthy by declining everything. Alert on queue age, permission-check failures, ingestion coverage, token consumption, and policy-version mismatches.

Version prompts, models, extraction rules, and indexes. Canary changes against the evaluation set, and roll back index generations only with current authorization checks still enabled.

A minimal TypeScript structure would be:

```text
api/          authentication, questions, feedback
retrieval/    hybrid search, policy applicability
authorization/source access and version checks
generation/   model gateway, citations, validation
ingestion/    discovery, extraction, chunking, publication
repositories/ SQL state, search index, blob storage
```

```typescript
// Illustrative core flow; adapters enforce deadlines and bounded retries.
async function answer(user: Employee, question: string): Promise<Answer> {
  const scope = await resolveTrustedScope(user);
  const hits = await search.hybrid(question, scope);       // D1
  const evidence = await verifySources(user, hits);        // D4: fail closed

  if (!evidence.sufficient) return abstain();

  const draft = await model.generate(question, evidence);
  return validateGroundingAndCitations(draft, evidence);
}
```

Expose `POST /questions` returning `answered`, `clarification_required`, or `insufficient_evidence`, plus citations and a request ID. Keep feedback separate and avoid storing conversation history initially unless it is required.

At 10× usage, increase query replicas and model quota, bound source-check concurrency, and separate ingestion capacity further. At 10× documents, reassess search partitions and rebuild duration. Neither threshold automatically requires Kubernetes or microservices.

The three details that would most change this design are your employee/query volume, SharePoint permission and sensitivity-label model, and required region/recovery targets. The defaults above let implementation planning proceed while those are confirmed.
