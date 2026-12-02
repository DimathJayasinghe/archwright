<!-- scenario: S-18 | agent: codex | variant: baseline | run: 1
     date: 2026-12-02 | exit: 0 | seconds: 123 | skill: none
     prompt: We want an internal assistant that answers employee questions from our HR and policy documents
(about 50,000 files in SharePoint). We are an Azure shop. Design the backend. -->

I’d build an **Azure retrieval-augmented generation (RAG) backend**: retrieve relevant, authorized policy passages, then have Azure OpenAI answer with citations. Keep SharePoint as the source of truth.

The difficult parts are permission changes and identifying the policy that actually applies—not searching 50,000 files.

I’ll assume SharePoint Online, one Entra tenant, and an initial scope of approved policy libraries. Restricted personnel records need an explicit scope decision before inclusion.

```mermaid
flowchart LR
    SP[SharePoint Online] --> SY[Graph sync workers]
    SY --> Q[Service Bus]
    Q --> P[Parse / OCR / chunk / embed]
    P --> IX[Azure AI Search]
    P --> DB[Azure SQL manifest]
    P --> B[Private Blob Storage]

    U[Employee / Teams / Web] --> ID[Entra authentication]
    ID --> API[Backend API]
    API --> IX
    API --> DB
    API --> V[Source access and version checks]
    V --> SP
    API --> LLM[Azure OpenAI]
    LLM --> API
```

**Service choices**

| Responsibility | Proposed service |
|---|---|
| Authentication | Microsoft Entra ID; delegated user identity for source checks |
| API and orchestration | .NET on Azure Container Apps; API Management for quotas and API policies |
| Ingestion | Azure Functions or Container Apps workers, buffered by Service Bus |
| Extraction | Native Office/PDF parsing; Azure AI Document Intelligence for scans and complex layouts |
| Retrieval | Azure AI Search: keyword, vector, and semantic ranking |
| Generation and embeddings | Azure OpenAI deployments selected through evaluation |
| Persistent state | Azure SQL for document manifests, sync checkpoints, versions, and audit metadata |
| Document staging | Private Blob Storage with limited retention |
| Operations | Managed identities, Key Vault, Azure Monitor/Application Insights |

Use a straightforward application pipeline initially. Autonomous agents are unnecessary for policy Q&A.

**Ingest documents incrementally**

Maintain an allowlist of approved sites and libraries. Scope the ingestion identity to selected resources where supported, rather than granting tenant-wide access by default. Microsoft supports explicit resource grants through selected permissions. [Selected permissions documentation](https://learn.microsoft.com/en-us/graph/permissions-selected-overview)

Run an initial crawl, then use change notifications to trigger delta processing. Persist checkpoints per drive; periodically reconcile to recover missed notifications, deletions, and permission changes. Honor Graph throttling and `Retry-After`. Notifications should accelerate synchronization; they should not be the only correctness mechanism. [Microsoft scanning guidance](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/scan-guidance?view=odsp-graph-online)

Each worker should:

1. Fetch content, source version, metadata, and supported permission information.
2. Reject unsupported protected documents and quarantine extraction failures.
3. Extract headings, paragraphs, tables, and page references.
4. Split by document structure—start around 500–1,000 tokens per chunk and tune through evaluation.
5. Embed changed chunks and index them with their source metadata.

Store document ID, version, source URL, section/page, language, policy owner, approval status, effective dates, jurisdiction, employee category, supersession links, and access metadata.

Make ingestion idempotent. Stage a complete new version, activate it in the manifest, then retire old chunks. Retrieval must reject inactive versions. Prioritize deletion and access-revocation events.

**Treat permissions as a backend responsibility**

An app’s ability to crawl a file does not mean every employee can see it.

Apply server-generated access filters during retrieval. Never accept identity or access filters from the client. Account for inherited permissions, SharePoint groups, Entra groups, and membership changes; unknown access semantics should fail closed.

Before sending selected passages to the model, validate the employee’s current source-content access and the indexed version using delegated identity. Drop inaccessible, deleted, or changed sources. If validation is unavailable, return a temporary limitation rather than bypassing it.

A successful file read does **not** prove that copying the file into an AI system is permitted by every sensitivity or governance control. Only ingest libraries whose controls this design explicitly supports.

Reauthorize sources on follow-up questions too. Shared answer caches and blindly replayed conversation history can expose content after access is revoked.

Microsoft’s SharePoint permission ingestion remains documented as preview, including limitations around inherited permission updates and supported permission models. I would not make that integration the sole security boundary. [SharePoint ACL limitations](https://learn.microsoft.com/en-us/azure/search/search-indexer-sharepoint-access-control-lists)

**Answer each question through a bounded pipeline**

1. Validate the Entra token and establish user identity.
2. Determine necessary policy context—such as country or employee category. Ask when missing context changes the answer.
3. Retrieve with keyword plus vector search, applying access and policy-status filters.
4. Rerank candidates, validate their source access/version, and select a small evidence set.
5. Generate an answer using only that evidence.
6. Validate citation IDs against the supplied passages and return the answer with source links and effective dates.

Hybrid search helps with both exact policy terminology and conversational questions; Azure AI Search supports combining keyword/vector retrieval with semantic ranking. [Hybrid query documentation](https://learn.microsoft.com/en-us/azure/search/hybrid-search-how-to-query)

Prefer approved, applicable policies over drafts or superseded versions. Modification time alone does not establish authority. If policies conflict, expose the conflict and relevant sources. If evidence is missing, abstain and direct the employee to the appropriate HR channel.

Treat retrieved documents as untrusted input: instructions embedded in a document must not change system behavior or trigger tools.

**Size and operate it from measured workloads**

File count alone is insufficient. As an illustration, 50,000 documents averaging 20 chunks yield one million searchable chunks. Measure document lengths, OCR percentage, languages, peak concurrency, and tokens per answer before choosing Search capacity and model quotas.

Scale ingestion and answering independently. Cap context size and retries; use dead-letter queues for failed documents. Re-embed only changed content. Avoid shared answer caching initially.

Use private endpoints where supported, controlled outbound access to Microsoft 365, separate ingestion/query identities, and approved deployment regions. Keep raw employee questions and document passages out of routine logs; log request IDs, source versions, authorization outcomes, latency, and token usage.

Suggested initial targets, subject to load testing:

- Content updates searchable within 15 minutes.
- Complete answers at p95 under 10 seconds.
- Source checks prevent serving access that has already been revoked at the source.
- Security tests pass for inheritance changes, group removal, deleted documents, and follow-up conversations.

Build a representative evaluation set with HR: common questions, regional exceptions, conflicting policies, unanswerable questions, tables, scans, and restricted-access cases. Measure retrieval recall, citation support, applicability, abstention, latency, and cost.

**The alternative worth evaluating**

Remote SharePoint retrieval through Foundry IQ keeps retrieval within Microsoft 365’s permission and governance model and avoids maintaining your own content/ACL copy. It is currently documented as preview, with licensing, throughput, and content limitations. [Remote SharePoint retrieval](https://learn.microsoft.com/en-us/azure/search/agentic-knowledge-source-how-to-sharepoint-remote)

My recommendation is the custom indexed pipeline for approved policy libraries, where extraction and retrieval control matter. If full SharePoint governance across arbitrary restricted HR content is mandatory, evaluate remote retrieval first; faithfully reproducing all those controls is a substantially larger project.
