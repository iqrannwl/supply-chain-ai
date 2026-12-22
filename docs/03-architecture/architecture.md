# SupplyChain AI — Architecture baseline (Prompt 3)

| | |
|---|---|
| Status | **DRAFT — awaiting review** (gate before Prompt 4: architecture accepted) |
| Version | 0.1 · 22 December 2026 |
| Inputs | [PRD/SRS](../02-prd-srs/prd-srs.md) · [Discovery](../01-discovery/discovery-package.md) · Playbook Prompt 3 |
| Decisions | [ADR index](adr/README.md) |

**Summary.** SupplyChain AI is one **modular monolith** (FastAPI) that owns every business rule and every write to business tables. Around it run separate processes for the things that behave differently: the Next.js web app, an **AI engine** (LangGraph) that can only *propose* tool calls, a **workflow worker** (Temporal) for long-running processes, a **document worker** for OCR/extraction, and an **outbox relay** that publishes domain events to RabbitMQ. PostgreSQL is the single system of record, with tenant isolation enforced in the application layer and again by row-level security.

Assumptions needing confirmation are marked **[CONFIRM]** and collected in §13.

---

## 1. Diagrams

### 1.1 System context

```mermaid
flowchart TB
  subgraph Users
    IU[Internal users<br/>admin, buyer, planner,<br/>warehouse, approver, reviewer, exec, auditor]
    SU[Supplier users]
  end
  SCAI[[SupplyChain AI]]
  IDP[Identity provider<br/>OIDC]
  ERP[Customer ERP<br/>design partner]
  LLM[Model providers<br/>via gateway]
  STT[Speech provider<br/>MVP+]
  EMAIL[Email provider<br/>MVP+]
  AV[Malware scanner]

  IU -->|HTTPS| SCAI
  SU -->|HTTPS portal| SCAI
  SCAI -->|OIDC login| IDP
  SCAI <-->|API / webhooks| ERP
  SCAI -->|tenant-policy gated| LLM
  SCAI --> STT
  SCAI --> EMAIL
  SCAI --> AV
```

### 1.2 Containers

```mermaid
flowchart LR
  subgraph Edge
    LB[Load balancer + WAF + TLS]
  end
  subgraph App
    WEB[web<br/>Next.js: app + supplier portal + BFF]
    API[api<br/>FastAPI modular monolith<br/>ALL business rules + writes]
    RELAY[outbox-relay<br/>Postgres outbox → RabbitMQ]
    WFW[workflow-worker<br/>Temporal activities → domain services]
    DOCW[document-worker<br/>OCR + extraction]
    AIE[ai-engine<br/>LangGraph orchestrator + model gateway]
  end
  subgraph Data
    PG[(PostgreSQL + pgvector<br/>RLS)]
    RD[(Redis<br/>cache, rate limits)]
    MQ[[RabbitMQ<br/>domain events]]
    S3[(Object storage<br/>S3 / MinIO)]
    TMP[[Temporal]]
  end
  LB --> WEB
  LB -->|/api, /webhooks| API
  WEB -->|server-side calls, user token| API
  WEB -->|AI chat stream| AIE
  AIE -->|tool proposals, user-delegated token| API
  AIE -->|own schema ai_runtime| PG
  API --> PG
  API --> RD
  API --> S3
  API -->|start / signal| TMP
  RELAY --> PG
  RELAY --> MQ
  MQ --> API
  TMP --> WFW
  WFW --> PG
  DOCW --> S3
  DOCW -->|results via document module| PG
  TMP --> DOCW
  DOCW -->|LLM extraction| AIE
```

Notes:
- `api`, `workflow-worker`, `document-worker` and `outbox-relay` are **one Python codebase** (package `scai`) with different entry points (ADR-0011). Workers call domain services in-process with an explicit tenant context; they never write SQL to another module's tables.
- `ai-engine` is a **separate codebase** that does not depend on `scai` domain code. It reaches business data only through the API's AI tool endpoint (ADR-0005). It writes only to its own `ai_runtime` schema (conversation checkpoints).
- Event consumers (notifications, analytics projections, integration outbound) run inside `api` processes in MVP as RabbitMQ consumer tasks; they move to their own process when evolution criteria (§12) are met.

### 1.3 Components inside the API (modules)

```mermaid
flowchart TB
  subgraph platform[Platform modules]
    IDN[identity<br/>users, sessions, memberships]
    TEN[tenancy<br/>tenant, org, legal entity, site, settings]
    AUTHZ[authz<br/>roles, scopes, policy checks]
    AUD[audit]
    OUTB[outbox / events]
    IDEM[idempotency]
    NTF[notifications]
  end
  subgraph domain[Business modules]
    CAT[catalog<br/>product, category, UOM]
    SUP[suppliers]
    WH[warehouses<br/>locations]
    INV[inventory<br/>ledger, balances, reservations, replenishment]
    PRC[procurement<br/>requisition, rfq, quotation, po, receiving]
    APR[approvals<br/>policies, requests]
    DOC[documents]
    ANL[analytics<br/>KPI definitions, projections]
  end
  subgraph edge[Edge modules]
    AIT[ai_tools<br/>agent + tool registry, policy layer, tool executor]
    INT[integrations<br/>connectors, mapping, sync]
    PRT[portal<br/>supplier-facing API surface]
  end
  PRC --> CAT & SUP & WH & INV & APR
  INV --> CAT & WH
  DOC --> PRC
  AIT --> INV & PRC & CAT & SUP & WH
  INT --> CAT & SUP & INV & PRC
  PRT --> PRC & SUP
  ANL -.events.-> INV & PRC & APR & DOC
  domain --> platform
  edge --> platform
```

Arrows mean "calls the public service interface of". Every module depends on platform modules.

---

## 2. Domain boundaries and ownership rules

### 2.1 Module ownership

| Module | Owns (tables / aggregates) | Public interface examples | Must not |
|---|---|---|---|
| tenancy | Tenant, Organization, LegalEntity, Site, TenantSettings | `get_settings(ctx)` | — |
| identity | User, Membership, Invitation, SupplierUserLink | `current_principal()` | Store passwords |
| authz | Role, Permission, RoleAssignment(scope) | `require(ctx, action, resource)` | Be bypassed by any module |
| audit | AuditEvent | `record(ctx, event)` | Allow update/delete |
| catalog | Product, Category, UOM, ProductUOM, Barcode, SupplierProduct | `get_product`, `convert_qty` | Change a used UOM factor |
| suppliers | Supplier, SupplierContact, SupplierDocument, SupplierCategory | `assert_eligible(supplier, purpose)` | — |
| warehouses | Warehouse, Location | `resolve_location` | Delete referenced locations |
| inventory | StockLedger, StockBalance, Reservation, Transfer, Adjustment, ReplenishmentParams | `post_movement(cmd)`, `reserve`, `replenishment.calculate` | Expose balance writes |
| procurement | Requisition, RFQ, RFQSupplier, Quotation, PurchaseOrder, Receipt (+lines) | `submit_requisition`, `compare_quotations`, `post_receipt` | Write ledger rows (must call inventory) |
| approvals | ApprovalPolicy(+Version), ApprovalRequest, ApprovalStep | `request_approval(doc)`, `decide` | Call an LLM |
| documents | Document, DocumentVersion, ExtractionResult, ReviewDecision | `accept(doc)` → calls owning module command | Commit business records itself |
| ai_tools | Agent, AgentVersion, Tool, ToolExecution, PolicyDecision, ModelUsage (reported) | `execute_tool(ctx, proposal)` | Contain business rules (delegates to modules) |
| integrations | Integration, ConnectorConfig, SyncJob, SyncRecord, DeadLetter, FieldMapping | `run_sync` | Store secrets in DB (refs only) |
| notifications | Notification, Preference | `notify` | Include data the recipient cannot read |
| analytics | KpiDefinition, read projections | `get_kpis(ctx)` | Be source of truth for anything |

### 2.2 Rules

1. **One owner per table.** Only the owning module's repository reads or writes its tables. Other modules call its public interface (`scai.<module>.api`) or react to its events. Enforced by `import-linter` contracts in CI (ADR-0011).
2. **Business invariants live in domain services**, not in routers, workers, AI tools or SQL triggers. (Exception: database constraints are added as a second line of defence.)
3. **Cross-module writes in one transaction are allowed inside the monolith** when the use case needs atomicity (e.g. receipt posting + ledger entries + PO line update). The orchestrating service lives in the module that owns the use case (procurement for receiving) and calls the other module's interface within the same unit of work.
4. **Read models may join across modules** only inside `analytics` projections or dedicated read services, never for writes.
5. **No module trusts input tenant IDs**; all receive a `RequestContext` (tenant, principal, scopes, correlation id) from the platform layer.
6. **Shared kernel is minimal:** `Money`, `Quantity`, `UomCode`, `TenantId`, ids, clock, errors. Nothing domain-specific.

---

## 3. Request, event and workflow flows

### 3.1 Synchronous request (example: post a receipt)

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant W as web (Next.js BFF)
  participant A as api
  participant DB as PostgreSQL
  B->>W: POST /receipts/{id}:post (session cookie)
  W->>A: POST /api/v1/receipts/{id}:post<br/>Bearer access token, Idempotency-Key, If-Match, X-Correlation-Id
  A->>A: authenticate token → principal
  A->>DB: resolve membership + role assignments (cached in Redis 60 s)
  A->>A: authz.require(post_receipt, warehouse scope)
  A->>DB: BEGIN; SET LOCAL app.tenant_id = T
  A->>DB: idempotency check (insert key or return stored response)
  A->>DB: lock PO lines + balances (SELECT … FOR UPDATE)
  A->>DB: insert StockLedger rows, update StockBalance,<br/>update PO lines/state, insert AuditEvent, insert Outbox rows
  A->>DB: store idempotent response; COMMIT
  A-->>W: 200 receipt (ETag)
  W-->>B: 200
```

### 3.2 Event flow (transactional outbox)

```mermaid
sequenceDiagram
  participant A as api (command)
  participant DB as PostgreSQL outbox
  participant R as outbox-relay
  participant MQ as RabbitMQ (topic exchange domain.events)
  participant C as consumers (notifications, analytics, integrations)
  A->>DB: insert event row in same transaction as business change
  R->>DB: poll unpublished rows (FOR UPDATE SKIP LOCKED)
  R->>MQ: publish with publisher confirms
  R->>DB: mark published
  MQ->>C: deliver (routing key = event_type)
  C->>C: dedupe by event_id (inbox table), set tenant context
  C->>DB: apply side-effect via owning module
  Note over C,MQ: N retries with backoff → dead-letter queue + alert
```

Guarantees: at-least-once delivery; per-aggregate ordering is not guaranteed by RabbitMQ, so consumers use `aggregate_version` to ignore stale events.

### 3.3 Durable workflow flow (example: RFQ due-date close)

```mermaid
sequenceDiagram
  participant A as api
  participant T as Temporal
  participant WF as workflow-worker
  A->>T: start RfqLifecycleWorkflow(rfq_id, tenant_id, due_at) on issue (workflow id = rfq_id)
  T->>WF: timer until due_at (signal "extend_due" resets timer)
  WF->>WF: activity close_rfq(ctx) → procurement.close_rfq (domain service, idempotent)
  WF->>WF: activity expire_open_invitations
  Note over WF: Activities retry with backoff; domain commands are idempotent<br/>so replays are safe
```

MVP workflows: RFQ lifecycle, document pipeline, connector sync (initial/incremental/scheduled), inventory reconciliation (scheduled), approval reminders. Temporal is used **only** where a process waits on time or humans or needs step-level retry; simple async reactions use events (ADR-0004).

---

## 4. Authentication, tenant context and authorization

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant W as web BFF
  participant I as IdP (OIDC)
  participant A as api
  U->>W: open app
  W->>I: Authorization Code + PKCE (org/tenant hint)
  I-->>W: ID token + access token (sub, org_id, aud=scai-api)
  W->>W: store tokens server-side; httpOnly, Secure, SameSite=Lax session cookie
  U->>W: action
  W->>A: Bearer access token
  A->>A: verify signature (JWKS), iss, aud, exp
  A->>A: map (iss, sub) → User; org_id → Tenant; verify active Membership
  A->>A: load RoleAssignments(scope) → Principal
  A->>A: RequestContext{tenant, principal, scopes, correlation_id}
  A->>A: router dependency → authz.require(action, resource) per endpoint
  A->>A: repository adds tenant filter; DB session SET LOCAL app.tenant_id
```

Rules:
- The tenant is derived from **verified token claims plus a membership row**, never from a header, path or body (BR-GLB-05).
- Supplier portal users use a **separate OIDC client and audience** (`scai-portal`) and a separate cookie; their principal carries `supplier_id`, and the `portal` module adds a supplier filter on every query (NFR-ISO-07).
- Authorization is a two-step check: **RBAC** (role grants action) then **ABAC** (resource's legal entity/site/warehouse ⊂ assignment scope, plus resource-specific rules such as "own requisition"). List endpoints apply scope as a query filter, not as post-filtering.
- Background work carries a **signed context envelope** (tenant, actor, on-behalf-of, correlation id). Workers verify the signature and build the same `RequestContext`.
- Platform-operator actions (tenant provisioning) use a separate operator role and are audited; operators do not get tenant data access by default.

---

## 5. AI tool execution and approval sequence

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant W as web
  participant E as ai-engine (LangGraph)
  participant G as model gateway
  participant A as api /ai/tools
  participant P as policy layer (ai_tools)
  participant D as domain service
  U->>W: "Which SKUs in North will stock out in 14 days? Draft a requisition."
  W->>E: chat request + user access token (short-lived, aud=scai-ai)
  E->>A: GET /ai/context (allowed agents/tools for this user)
  E->>G: classify + plan (tenant model policy)
  G-->>E: tool call proposal replenishment.calculate{warehouse:"North", horizon:14}
  E->>A: POST /ai/tools/replenishment.calculate:execute<br/>(user token exchanged for on-behalf-of token, run_id, idempotency key)
  A->>P: evaluate(actor, tenant, tool, args, budgets)
  P-->>A: allow (reason codes, policy version)
  A->>D: replenishment.calculate(ctx, args) — same service as UI
  D-->>A: result + freshness
  A-->>E: typed result (record refs)
  E->>G: compose answer
  E->>A: POST /ai/tools/requisition.create_draft:execute
  A->>P: evaluate → allow (risk=draft, user has requisition:create in scope)
  A->>D: requisitions.create_draft(ctx) — normal validation
  A-->>E: draft id
  E-->>W: streamed answer + sources + draft link
  U->>W: reviews draft, clicks Submit (normal UI, normal approval)
```

Key properties:
- The model never sees credentials and never chooses tenant, user or scope: `ai-engine` passes the user's token; the API derives context.
- Tool arguments are validated against the registered JSON schema **in the API**; unknown fields are rejected.
- `needs_approval` results return a structured reason to the agent; the agent can only tell the user what to do. **No `write`-risk tool is registered in MVP** (PRD §8).
- Every proposal, decision and execution is stored (`ToolExecution`, `PolicyDecision`) and audited with `actor_type=ai_agent, on_behalf_of_user_id`.
- Budgets (tool calls, tokens, time) are enforced in the orchestrator **and** tool-call count/rate is enforced in the API per run id.

---

## 6. Integration adapter architecture and canonical model

```mermaid
flowchart LR
  subgraph integrations module
    REG[Connector registry]
    CFG[Connection config<br/>+ secret reference]
    MAP[Field mapping<br/>versioned]
    SYNC[Sync engine<br/>initial / incremental / outbound]
    DLQ[Dead letters + replay]
    REC[Reconciliation]
  end
  ADP1[Fake ERP adapter]
  ADP2[Design-partner ERP adapter]
  CAN[(Canonical contracts<br/>CanonicalProduct, CanonicalSupplier,<br/>CanonicalStockBalance, CanonicalPO, CanonicalReceipt)]
  DOM[Domain modules<br/>via public commands]
  ERP[(Customer ERP)]
  ADP2 <--> ERP
  ADP1 --> CAN
  ADP2 --> CAN
  CAN --> SYNC --> DOM
  DOM -- events --> SYNC --> CAN --> ADP2
  SYNC --> DLQ
  SYNC --> REC
  CFG --> ADP2
  MAP --> SYNC
```

- **Adapter contract** (Python protocol): `validate_connection`, `list_changes(entity, cursor)`, `fetch(entity, ids)`, `push(entity, canonical_record)`, `verify_webhook(request)`, `capabilities()`. Adapters only translate between ERP and canonical records; they contain no business rules.
- **Canonical records** carry `external_system`, `external_id`, `external_version/updated_at`, and payload in internal units (decimal, explicit UOM/currency codes after mapping).
- **External ID map** table links `(integration_id, entity, external_id) → internal id`, unique per tenant.
- **Source-of-truth matrix** per tenant and entity decides direction and which fields may be updated by sync (FR-INT-05). Conflicts go to a review list.
- Sync runs as Temporal workflows (cursor checkpointing, retries, pause/resume), writing through domain commands with idempotency key `integration:{id}:{entity}:{external_id}:{external_version}`.
- Credentials live in the secret manager; DB stores only a reference. Adapters receive credentials at runtime from the secrets client.

---

## 7. Storage choices and data lifecycle

| Store | Used for | Not used for | Lifecycle |
|---|---|---|---|
| PostgreSQL (one cluster, schemas per area: `core`, `ai_runtime`, `temporal` only if self-hosted) | All business data, audit, outbox/inbox, idempotency keys, AI tool execution records, pgvector embeddings (catalog semantic search, tenant-filtered) | Files, cache | PITR backups; retention jobs per PRD §11.2; tenant export/delete job |
| Redis | Authz cache (60 s), rate-limit counters, short-lived query cache, SSE fan-out | Idempotency, locks for stock, anything that must survive restart | Ephemeral; no persistence required |
| RabbitMQ | Domain event fan-out, consumer retries, DLQ | Workflow state, long delays, commands needing a reply | Messages expire from DLQ after 14 days (proposed) after alert |
| Temporal | Workflow state, timers, activity retries | Business data storage | Workflow history retention 30 days (proposed) |
| Object storage | Uploaded documents, generated PO PDFs, exports, backups | Anything queried by field | Tenant-prefixed keys, versioning on, SSE encryption, lifecycle rules per retention |
| Secrets manager | Integration credentials, provider API keys, signing keys | — | Rotation policy per secret type |

Data lifecycle highlights:
- **Ledger**: append-only; never deleted while the tenant is active.
- **Soft archive** for referenced master data; hard delete only through tenant exit.
- **Tenant exit**: export job → verification → crypto-shred per-tenant object storage prefix and delete rows (orchestrated workflow with audit certificate).
- **AI conversations**: `ai_runtime` checkpoints purged after retention; tool execution audit kept with audit retention.

---

## 8. Reliability, scaling and failure isolation

| Concern | Design |
|---|---|
| Stock correctness | Single DB transaction per command; row locks on balance rows (deterministic lock order by `(product_id, location_id, state)` to avoid deadlocks); idempotency keys stored in same transaction; reconciliation job. |
| Retries | Clients retry with the same idempotency key; Temporal retries activities; consumers dedupe by `event_id`. |
| Failure isolation | AI, document extraction, sync and event consumers run in separate processes/pools, so provider slowness cannot exhaust API workers. API calls to external services (IdP JWKS, AV scanner) have timeouts and circuit breakers. |
| Degraded modes | AI unavailable → core app works, AI panel shows status. RabbitMQ down → outbox accumulates, business commands continue. Temporal down → RFQ auto-close/doc pipeline delayed; commands still work; workflows resume. Redis down → caches bypassed, rate limiting falls back to per-instance limits. |
| Scaling | Stateless `api`/`web`/`ai-engine` scale horizontally behind the load balancer. Workers scale on queue depth / Temporal task queue backlog. Postgres: vertical first, then read replica for analytics/dashboard reads; partition `stock_ledger` and `audit_event` by month when > ~100M rows (evolution trigger). |
| Connection pooling | PgBouncer (transaction pooling) — compatible with `SET LOCAL` tenant setting because it is transaction-scoped. |
| Back-pressure | Per-tenant rate limits on API and AI; document worker concurrency per tenant capped so one tenant's bulk upload cannot starve others. |
| Timeouts | API request 30 s; AI request 60 s; tool call 10 s; extraction activity 5 min. |

---

## 9. Threat model and security controls (baseline; full review in Prompt 39)

| Threat (STRIDE) | Example | Controls |
|---|---|---|
| Spoofing | Forged tokens; supplier impersonation | OIDC with JWKS validation, audience separation (`scai-api`, `scai-portal`, `scai-ai`), short-lived tokens, MFA-ready IdP, expiring single-use supplier invitations |
| Tampering | Edit ledger; alter approvals; replay webhooks | No balance write API; append-only ledger/audit grants; optimistic concurrency; webhook signature + timestamp + nonce; signed job envelopes |
| Repudiation | "I didn't approve that" | Audit event per decision with policy version, actor, correlation id; AI actions record on-behalf-of |
| Information disclosure | Cross-tenant/IDOR; supplier sees competitor quote; secrets in logs; data sent to LLM | Context-derived tenant + scoped repositories + RLS; supplier filter; log redaction middleware; secrets manager; tenant AI provider policy; field-level redaction in gateway |
| Denial of service | Large uploads; AI cost exhaustion; noisy tenant | Upload limits; per-tenant rate limits and AI budgets; worker concurrency caps; WAF |
| Elevation of privilege | Role escalation; prompt injection drives tools; SSRF via integration URLs | Admin-only role changes with audit and no self-grant; tool allowlist + policy layer + domain revalidation; documents treated as data; outbound URL allowlist for connectors; no arbitrary code/SQL tools |

Additional controls: CSRF protection on BFF (SameSite + token for mutations), strict CSP, dependency/secret/container scanning in CI, least-privilege DB roles (`scai_app` without `BYPASSRLS`, `scai_migrator` owns schema), encryption at rest/in transit.

---

## 10. Deployment topology

### 10.1 Local (Docker Compose — Prompt 7)
`web`, `api`, `ai-engine`, `workflow-worker`, `document-worker`, `outbox-relay`, `postgres` (pgvector), `redis`, `rabbitmq` (management), `minio`, `temporal` dev server (+UI), `keycloak` (local OIDC), `clamav`, `otel-collector` + `grafana`/`prometheus` (optional profile). A **mock model provider** is the default; real providers only via explicit `.env` settings.

### 10.2 Staging and production **[CONFIRM: cloud = AWS, Q-05]**

```mermaid
flowchart TB
  CDN[CloudFront + AWS WAF] --> ALB[Application Load Balancer]
  subgraph VPC
    subgraph appnet["Private app subnets: ECS Fargate"]
      WEB[web]
      API[api]
      AIE[ai-engine]
      WFW[workflow-worker]
      DOCW[document-worker]
      REL[outbox-relay]
      AV[clamav]
      OTEL[otel-collector]
    end
    subgraph datanet["Private data subnets"]
      RDS[(RDS PostgreSQL Multi-AZ<br/>+ pgvector, PITR)]
      EC[(ElastiCache Redis)]
      AMQ[[Amazon MQ for RabbitMQ<br/>cluster]]
    end
  end
  S3[(S3 — SSE-KMS, versioning)]
  SM[Secrets Manager + KMS]
  TC[[Temporal Cloud]]
  OBS[Managed Prometheus/Grafana + logs]
  ALB --> WEB & API
  WFW --> TC
  DOCW --> TC
  API --> TC
  appnet --> S3
  appnet --> SM
  OTEL --> OBS
```

| Environment | Differences |
|---|---|
| Staging | Same topology, smaller sizes, single-AZ data stores allowed, synthetic data only, real IdP test tenant, mock or sandbox model providers, ERP sandbox. |
| Production | Multi-AZ RDS and MQ, ≥ 2 tasks per stateless service, deletion protection, manual approval gate for deploys (Prompt 8), backups to a separate account/region (Prompt 40). |

---

## 11. Decision summary

| Topic | Decision | ADR |
|---|---|---|
| Shape | Modular monolith + separately deployed workers | [0001](adr/0001-modular-monolith.md) |
| Database | PostgreSQL system of record, pgvector, RLS defence in depth | [0002](adr/0002-postgresql.md), [0010](adr/0010-tenant-isolation.md) |
| Events | RabbitMQ topic exchange + transactional outbox | [0003](adr/0003-rabbitmq-outbox.md) |
| Workflows | Temporal for time/human/multi-step processes | [0004](adr/0004-temporal.md) |
| AI orchestration | LangGraph in separate `ai-engine`; tools executed only by API | [0005](adr/0005-langgraph-ai-engine.md) |
| Model access | Provider-independent gateway in `ai-engine` | [0006](adr/0006-model-gateway.md) |
| Files | S3-compatible object storage | [0007](adr/0007-object-storage.md) |
| Hosting | Containers on managed services | [0008](adr/0008-deployment.md) |
| Identity | Standard OIDC relying party; provider pluggable | [0009](adr/0009-identity-oidc.md) |
| Code layout | Python uv workspace + pnpm workspace; enforced import rules | [0011](adr/0011-repo-layout-and-module-rules.md) |
| Cache | Redis for cache and rate limits only | [0012](adr/0012-redis-scope.md) |
| Frontend | Next.js with server-side BFF; portal in same app, separate client/session | [0013](adr/0013-frontend-bff.md) |

## 12. Evolution criteria — when to extract a service

Extract a module into its own deployable **only** when at least one of these is true and measured, and an ADR records it:

1. **Independent scaling need**: the module's load profile forces scaling the whole API (e.g. analytics queries > 30% of API CPU, or sustained p95 breaches caused by one module).
2. **Failure isolation**: incidents in the module have degraded unrelated features twice in a quarter despite in-process bulkheads.
3. **Team ownership**: a dedicated team owns it and deploy coordination is slowing delivery (e.g. > 1 blocked release per sprint).
4. **Different runtime/compliance needs**: e.g. a connector requiring a different language/runtime, or data residency forcing a separate deployment.
5. **Data volume**: ledger/audit tables require separate storage engines or clusters.

Likely first candidates: `integrations` (connectors), `analytics` (read-heavy), `notifications`. **Not** candidates in the foreseeable future: inventory and procurement (they need shared transactions). Extraction prerequisites: the module already talks to others only via public interface and events (rule 2.2.1), owns its tables exclusively, and has contract tests.

## 13. Assumptions requiring confirmation

| ID | Assumption | Default used | Owner | Needed by |
|---|---|---|---|---|
| AA-01 | Cloud provider and region (Q-05) | AWS, single region near design partner | Founder + DevOps | Prompt 8 |
| AA-02 | Identity provider (Q-04) | Any OIDC provider with organizations and enterprise SSO; Keycloak locally. Shortlist in ADR-0009 | Architect | Prompt 9 |
| AA-03 | Temporal hosting | Temporal Cloud in staging/prod; dev server locally | Founder (cost) | Prompt 8 |
| AA-04 | RabbitMQ hosting | Amazon MQ for RabbitMQ | DevOps | Prompt 8 |
| AA-05 | OCR/layout engine | Pluggable; start with a managed OCR service or open-source (e.g. Tesseract/docTR) behind an interface — choose in Prompt 29 based on accuracy tests on design-partner samples | AI lead | Prompt 29 |
| AA-06 | Malware scanner | ClamAV container | Security | Prompt 29 |
| AA-07 | Model providers (Q-06) | Mock in dev; providers enabled per tenant by policy | Founder + security | Prompt 21 |
| AA-08 | Observability backend | Managed Prometheus/Grafana + log service of chosen cloud | DevOps | Prompt 37 |
| AA-09 | Single region / no data residency split in MVP | Yes | Founder | Prompt 8 |
| AA-10 | Expected pilot load stays within NFR-SCL-01 | Yes | Product owner | Prompt 38 |
| AA-11 | Ledger authoritative for pilot warehouses (Q-02) | Yes | Founder | Prompt 4 |

## Review gate — before Prompt 4

Please confirm: the module boundaries (§2.1), that the AI engine is a separate codebase talking to the API only through tool endpoints (§5, ADR-0005), RabbitMQ + Temporal both in MVP (ADR-0003/0004), and the assumptions in §13 — especially AA-01 (cloud), AA-02 (IdP) and AA-03 (Temporal Cloud cost).
