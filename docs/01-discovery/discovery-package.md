# SupplyChain AI — Discovery package (Prompt 1)

| | |
|---|---|
| Status | **DRAFT — awaiting product owner review** (gate: scope and requirements reviewed before Prompt 2) |
| Date | 22 December 2026 |
| Input | Build Prompt Playbook v1.0 (Prompts 0.1 and 1) |
| Audience | Founder, product, engineering leads |

## How to read this document

Every statement is tagged with its evidence level:

- **[FACT]** — stated in the playbook / product brief. Still a founder decision, not market proof.
- **[ASSUMPTION]** — a working hypothesis written by the analyst. Must be validated in discovery interviews before it drives scope.
- **[OPEN]** — an unresolved question that needs a named decision owner.

**No customer validation has happened yet.** Nothing here claims that a distributor has confirmed a problem, a price, or a willingness to pay. No regulation or specific ERP integration is asserted as required; those are listed as questions.

---

## 1. Problem statements and measurable business outcomes

### 1.1 Problem statements

| ID | Problem | Who feels it | Evidence |
|---|---|---|---|
| PS-01 | Stock positions are spread across ERP, WMS, spreadsheets and email, so buyers do not trust "available" numbers and re-check manually before committing. | Buyer, inventory planner, sales/CSR | [ASSUMPTION] |
| PS-02 | Replenishment is reactive: stockouts and excess stock are noticed after the fact rather than predicted from demand, lead time and open POs. | Inventory planner, ops manager | [ASSUMPTION] |
| PS-03 | Requisition → RFQ → quote → PO runs over email and spreadsheets; quotes are hard to compare (currency, UOM, MOQ, lead time) and the audit trail is weak. | Buyer, procurement manager, finance approver | [ASSUMPTION] |
| PS-04 | Approval rules live in people's heads or in rigid ERP configuration; approvals stall and segregation of duties is not enforced consistently. | Approver, finance, auditor | [ASSUMPTION] |
| PS-05 | Supplier documents (quotes, POs, invoices, delivery notes, catalogs) arrive as PDFs/scans and are keyed in by hand, creating delay and errors. | AP clerk, buyer, receiving clerk | [ASSUMPTION] |
| PS-06 | Supplier collaboration (RFQ responses, PO acknowledgement, delivery date updates) is via email, with no single status view. | Buyer, supplier contact | [ASSUMPTION] |
| PS-07 | Existing ERPs are hard to extend; companies want assistance and workflow on top of the ERP, not a replacement. | IT/ERP owner, COO | [FACT] product strategy (Prompt 0.1); customer appetite is [ASSUMPTION] |

### 1.2 Business outcomes (targets are hypotheses to baseline in the pilot)

Targets are expressed as *change from the customer's measured baseline*. No absolute numbers are promised until a baseline exists (see §9).

| ID | Outcome | Metric | Hypothesis target (pilot) |
|---|---|---|---|
| BO-01 | Fewer stockouts on tracked SKUs | Stockout events per 100 active SKUs per month | Measurable reduction vs baseline; target set after baseline |
| BO-02 | Faster requisition-to-PO | Median hours from requisition submit to PO sent | Reduction vs baseline |
| BO-03 | Less manual document keying | % of supported supplier documents processed via extraction + review | ≥ agreed % of pilot document volume |
| BO-04 | Better quote decisions | % of RFQs with ≥2 comparable quotes evaluated in-system | Increase vs baseline |
| BO-05 | Policy-compliant approvals | % of POs with complete approval trail matching policy | 100% of in-system POs |
| BO-06 | Trusted inventory numbers | Ledger vs counted balance discrepancy rate at cycle count | Reduction vs baseline |
| BO-07 | AI usefulness | % of AI drafts (requisitions, summaries) accepted with ≤ minor edits | Tracked; target set after week 2 of pilot |

---

## 2. ICP assumptions and vertical hypotheses

### 2.1 Ideal customer profile [ASSUMPTION]

- **Company:** mid-sized to enterprise wholesale/distribution businesses. Working range to test: ~50–2,000 employees, roughly 2–30 warehouses or stocking locations, 2,000–200,000 active SKUs, 50–2,000 active suppliers.
- **Systems:** already run an ERP (and sometimes a separate WMS/accounting system) that they will keep.
- **Buying centre:** COO / VP Operations (economic buyer), Head of Procurement, Inventory/Supply Planning lead, IT/ERP owner (technical gate), Finance (approval policy).
- **Trigger events:** stockout-driven revenue loss, ERP upgrade friction, procurement team growth, audit findings on approvals, new warehouse opening.
- **Disqualifiers:** companies wanting a full ERP/WMS replacement; companies with no system of record to integrate with; heavily regulated product handling (e.g. controlled substances) until compliance scope is known.

### 2.2 Vertical hypotheses — prioritise for interviews

| ID | Vertical | Why it might fit | Key risks / unknowns | Interview priority |
|---|---|---|---|---|
| V-1 | Industrial / MRO | Very large SKU counts, many suppliers, frequent RFQs, long-tail items, alternate UOMs (each/box/case) | Item master quality; heavy catalogue data | P0 |
| V-2 | Automotive parts | Many SKUs, cross-references/supersessions, multi-location stock, fast replenishment | Supersession/interchange logic may exceed MVP; core/returns flows | P1 |
| V-3 | Building materials | Bulky stock, multiple yards/branches, UOM conversion (piece/length/weight), project-driven demand | Job/project costing and delivery logistics may be out of MVP | P1 |
| V-4 | Electronics components | Price volatility, MOQs, lead-time variability, quote comparison matters | Lot/date-code traceability and compliance questions | P2 |
| V-5 | Food & beverage | Strong stock-rotation pain, frequent replenishment | Lot/batch, expiry (FEFO), cold chain and food-safety obligations likely required — **probably out of MVP** | P2 |

**Recommendation:** run first interviews in V-1 and one of V-2/V-3, because the MVP scope (no lot/expiry tracking) fits them best. [ASSUMPTION]

---

## 3. Personas and jobs-to-be-done

| ID | Persona | Primary jobs-to-be-done | MVP surface |
|---|---|---|---|
| P-01 | **Tenant admin** (IT/ops admin) | Set up organisation, legal entities, sites, warehouses, users, roles; connect ERP | Admin console |
| P-02 | **Buyer / purchasing agent** | "When stock is short, I want to raise and source a requisition fast so I can place the right PO without chasing emails." | Requisitions, RFQ, quote comparison, PO, Procurement agent |
| P-03 | **Inventory planner** | "I want to see where stock risk is and get a defensible replenishment suggestion so I act before a stockout." | Inventory views, Inventory agent, dashboard |
| P-04 | **Warehouse / receiving clerk** | "When goods arrive, I want to receive against the PO quickly and correctly so stock is right." | Receiving, transfers, adjustments, cycle count |
| P-05 | **Approver** (manager / finance) | "I want to approve within policy with the context in front of me, and know nothing bypassed me." | Approval inbox |
| P-06 | **AP / document clerk** | "I want supplier documents read for me, and only check what is uncertain." | Document review queue |
| P-07 | **Supplier contact** (external) | "I want to respond to RFQs and acknowledge POs in one place without seeing anyone else's data." | Supplier portal |
| P-08 | **Operations executive** | "I want trusted KPIs on stock health, spend and supplier performance." | Executive dashboard |
| P-09 | **Auditor / compliance** (read-only) | "I want to see who did what, when, under which policy." | Audit log views |

---

## 4. Current-state process maps [ASSUMPTION — to be replaced with interview findings]

### 4.1 Inventory replenishment (today)

```mermaid
flowchart LR
  A[ERP min/max report or spreadsheet] --> B[Planner checks stock in ERP + WMS + calls warehouse]
  B --> C{Reorder?}
  C -- yes --> D[Email/ERP requisition]
  C -- no --> E[Wait]
  D --> F[Buyer re-checks stock & supplier]
  E -.stockout found by sales.-> D
```

Pain points: multiple systems disagree; no reserved/in-transit view; replenishment math done in spreadsheets; stockout often found by sales first.

### 4.2 Requisition → RFQ → PO (today)

```mermaid
flowchart LR
  R[Requisition by email/ERP] --> A1[Manager approval by email]
  A1 --> Q[Buyer emails 2-5 suppliers]
  Q --> S[Quotes arrive as PDF / email body]
  S --> C[Spreadsheet comparison: currency, UOM, MOQ by hand]
  C --> A2[Finance approval if over threshold]
  A2 --> P[PO keyed into ERP and emailed]
  P --> K[Supplier ack by email, if at all]
```

Pain points: quote normalisation by hand; approval evidence scattered; no supplier status tracking; duplicate data entry.

### 4.3 Supplier onboarding (today)

Supplier sends forms/documents by email → buyer/finance keys into ERP → bank/tax checks done outside system → no structured approved-category list → no onboarding status visible.

### 4.4 Receiving and exception handling (today)

Goods arrive with delivery note → clerk matches to PO on paper or in ERP → short/over/damaged handled by email to buyer → stock adjusted later, sometimes without a reason code → invoice mismatches found by AP.

---

## 5. Functional requirements

Priority: **P0** = MVP (90-day), **P1** = MVP if capacity allows / early pilot, **P2** = post-MVP.

### Tenancy, identity and audit (FR-TEN)
| ID | Requirement | Pri |
|---|---|---|
| FR-TEN-01 | Create tenants with organisation, legal entities, sites and warehouses. | P0 |
| FR-TEN-02 | OIDC/OAuth2 login; MFA/SSO-ready provider abstraction. | P0 |
| FR-TEN-03 | Role-based permissions with contextual scope (legal entity, site, warehouse). | P0 |
| FR-TEN-04 | Every read/write is tenant-scoped server-side. | P0 |
| FR-TEN-05 | Append-only audit of security-sensitive and business actions, filterable by actor/resource/time. | P0 |
| FR-TEN-06 | SSO (SAML/OIDC enterprise) per tenant. | P1 |

### Master data (FR-MD)
| ID | Requirement | Pri |
|---|---|---|
| FR-MD-01 | Product/SKU master with categories, attributes, base + alternate UOMs, barcodes, active/inactive. | P0 |
| FR-MD-02 | UOM conversions validated per product; no floats. | P0 |
| FR-MD-03 | Supplier records with contacts, addresses, payment/delivery terms, status, approved categories. | P0 |
| FR-MD-04 | Supplier onboarding states (draft → pending approval → approved / rejected / suspended). | P0 |
| FR-MD-05 | Supplier–product cross-references (supplier SKU, pack size, MOQ, lead time). | P0 |
| FR-MD-06 | Warehouse → zone → aisle → rack → bin hierarchy; archive instead of delete when referenced. | P0 |
| FR-MD-07 | Bulk import (CSV) of products, suppliers, locations with validation report. | P1 |

### Inventory (FR-INV)
| ID | Requirement | Pri |
|---|---|---|
| FR-INV-01 | Immutable stock ledger; each movement has source transaction, actor, timestamp. | P0 |
| FR-INV-02 | Balance projection updated atomically with each ledger insert. | P0 |
| FR-INV-03 | Stock states: available, reserved, damaged, quarantined, in-transit. | P0 |
| FR-INV-04 | Commands: receive, issue, adjust (with reason), transfer, reserve, release, reverse. | P0 |
| FR-INV-05 | Idempotency keys on all stock commands; no direct balance-edit endpoint. | P0 |
| FR-INV-06 | Prevent negative stock unless tenant policy allows. | P0 |
| FR-INV-07 | Reconciliation job comparing balances to ledger. | P0 |
| FR-INV-08 | Cycle count and discrepancy review. | P1 |
| FR-INV-09 | Lot/batch/serial and expiry tracking. | P2 |

### Procurement (FR-PRC)
| ID | Requirement | Pri |
|---|---|---|
| FR-PRC-01 | Requisitions with lines, UOM, need-by date, site/warehouse, reason; draft → submitted → pending approval → approved/rejected/cancelled → converted. | P0 |
| FR-PRC-02 | RFQ from requisition or standalone; invite eligible suppliers; due dates. | P0 |
| FR-PRC-03 | Quotation capture (manual, portal or document) preserving original supplier values. | P0 |
| FR-PRC-04 | Deterministic quote comparison: currency normalisation (configured FX source + timestamp), UOM conversion, landed cost, flags for missing/expired/incomparable values. | P0 |
| FR-PRC-05 | PO lifecycle: draft → pending approval → approved → sent → acknowledged → partially received → received → closed / cancelled; revision history. | P0 |
| FR-PRC-06 | PO receiving posts to inventory through domain commands. | P0 |
| FR-PRC-07 | Supplier selection is a recorded human decision (no silent auto-select). | P0 |

### Approvals (FR-APR)
| ID | Requirement | Pri |
|---|---|---|
| FR-APR-01 | Configurable approval policies by amount/currency, legal entity, site, category, requester role. | P0 |
| FR-APR-02 | Sequential approvers; snapshot of policy version per approval. | P0 |
| FR-APR-03 | Prevent self-approval when policy forbids; invalidate approval when material fields change. | P0 |
| FR-APR-04 | Approval inbox with reason codes for blocked actions. | P0 |
| FR-APR-05 | Parallel approvers, delegation, timeout/escalation. | P1 |

### AI assistance (FR-AI)
| ID | Requirement | Pri |
|---|---|---|
| FR-AI-01 | Provider-independent model gateway with per-tenant policy, cost/latency logging, redaction. | P0 |
| FR-AI-02 | Agent and tool registries; tools are typed, permission-scoped and audited. | P0 |
| FR-AI-03 | Inventory agent: answer availability by product/warehouse/state, explain data freshness, summarise stockout risk, request deterministic replenishment calc, draft a requisition. | P0 |
| FR-AI-04 | Procurement agent: summarise requisitions, RFQ status, explain quote comparison, draft requisition/PO — drafts only, routed to approval. | P0 |
| FR-AI-05 | Central policy layer: allow / deny / needs-approval with reason codes; domain service revalidates at commit. | P0 |
| FR-AI-06 | Evaluation harness with release gate (tenant isolation, unauthorized PO, prompt injection, UOM ambiguity). | P0 |
| FR-AI-07 | Supplier intelligence agent (performance summaries, risk flags). | P1 |

### Documents (FR-DOC)
| ID | Requirement | Pri |
|---|---|---|
| FR-DOC-01 | Tenant-scoped upload with validation, malware scan, private storage, hash, versioning. | P0 |
| FR-DOC-02 | Extraction for supplier quotation and delivery note → typed fields with confidence and source location. | P0 |
| FR-DOC-03 | Human review queue: accept/edit/reject; original and corrected values kept; no auto-commit of uncertain financial/inventory changes. | P0 |
| FR-DOC-04 | Additional types: PO, invoice, product catalogue. | P1 |

### Voice (FR-VOC)
| ID | Requirement | Pri |
|---|---|---|
| FR-VOC-01 | Push-to-talk inventory queries in web app via speech gateway, routed to same orchestrator. | P1 |
| FR-VOC-02 | Read-back confirmation of critical values; voice cannot trigger transactions directly. | P1 |
| FR-VOC-03 | Streaming voice, mobile, multilingual. | P2 |

### Supplier portal (FR-SUP)
| ID | Requirement | Pri |
|---|---|---|
| FR-SUP-01 | Expiring invitation and isolated supplier identity. | P0 |
| FR-SUP-02 | RFQ inbox and quotation submission with attachments. | P0 |
| FR-SUP-03 | PO view and acknowledgement; delivery date updates. | P1 |

### Analytics (FR-ANL)
| ID | Requirement | Pri |
|---|---|---|
| FR-ANL-01 | Dashboard: inventory health, stockout risk, open approvals, PO status, document exceptions. | P0 |
| FR-ANL-02 | Each KPI has a documented formula, source, time window, currency/UOM treatment and freshness. | P0 |
| FR-ANL-03 | Spend, cycle time, supplier delivery performance, excess/slow-moving stock. | P1 |

### Integrations (FR-INT)
| ID | Requirement | Pri |
|---|---|---|
| FR-INT-01 | Connector framework: config, secure credentials, mapping, initial + incremental sync, retries, dead-letter, reconciliation, health. | P0 |
| FR-INT-02 | One design-partner ERP connector for agreed entities only (likely product, supplier, inventory balance, PO, receipt). ERP is **[OPEN]** until design partner chosen. | P0 |
| FR-INT-03 | In-app + email notifications for approvals, RFQs, exceptions, integration failures. | P0 (in-app) / P1 (email) |

---

## 6. Non-functional requirements

Numeric targets are **proposed** and must be confirmed in Prompt 2 and tested in Prompt 38.

| ID | Area | Requirement |
|---|---|---|
| NFR-SEC-01 | Security | Server-side tenant isolation on every request and background job; PostgreSQL RLS as defence in depth. |
| NFR-SEC-02 | Security | No secrets, credentials or sensitive personal data in source, logs or prompts. |
| NFR-SEC-03 | Security | OWASP Top 10 coverage; IDOR and cross-tenant tests in CI. |
| NFR-SEC-04 | Security | Supplier portal users see only their own supplier records. |
| NFR-SEC-05 | Security | Encryption in transit (TLS) and at rest for database and object storage. |
| NFR-SCL-01 | Scale (proposed) | Per tenant: 200k SKUs, 30 warehouses, 2k suppliers, 500 internal users, 5k stock movements/hour peak. |
| NFR-AVL-01 | Availability (proposed) | 99.5% monthly for pilot; 99.9% target for GA. |
| NFR-PRF-01 | Performance (proposed) | p95 < 300 ms for catalogue/inventory reads; p95 < 800 ms for stock commands; dashboard p95 < 2 s. |
| NFR-PRF-02 | Performance (proposed) | AI answer first token < 3 s, full answer p95 < 15 s. |
| NFR-REL-01 | Reliability | Stock commands are atomic and idempotent; workflows survive worker restarts (Temporal). |
| NFR-REL-02 | Recovery (proposed) | RPO ≤ 1 h, RTO ≤ 4 h for pilot; restore drill evidenced before release. |
| NFR-PRV-01 | Privacy | Data processing agreement per tenant; configurable retention for documents, transcripts, AI conversations; export and deletion on exit. Applicable laws **[OPEN]** per customer region. |
| NFR-PRV-02 | Privacy | Customer data not sent to a model provider without configured tenant policy. |
| NFR-LOC-01 | Localisation | Multi-currency, timezone-aware timestamps (UTC stored), configurable number/date formats; UI English-only in MVP, i18n-ready strings. |
| NFR-ACC-01 | Accessibility | WCAG 2.2 AA target for internal web UI and supplier portal. |
| NFR-OBS-01 | Observability | OpenTelemetry tracing with correlation IDs across API, queues, workflows and AI calls. |
| NFR-AUD-01 | Auditability | Every AI tool call records actor, tenant, inputs (redacted), decision, policy version. |

---

## 7. User stories with acceptance criteria (MVP core)

| ID | Story | Acceptance criteria (Given/When/Then) |
|---|---|---|
| US-01 | As a **tenant admin**, I can create sites, warehouses and users with roles so my team can work in scope. | Given an admin, when they create a warehouse under a site, then it is visible only to users with that site/warehouse scope in the same tenant. Given a user of tenant B, when they request tenant A's warehouse by ID, then they receive 404 and an audit event is recorded. |
| US-02 | As a **buyer**, I can create a product with base and alternate UOMs. | Given base UOM "EA" and alternate "CS = 12 EA", when a requisition line is entered in CS, then it stores the entered quantity and UOM and the base-equivalent as a decimal. Duplicate SKU in the same tenant is rejected with a clear error. |
| US-03 | As a **receiving clerk**, I can receive goods against a PO so stock is updated once. | Given a PO line of 100 EA, when I submit a receipt of 60 EA twice with the same idempotency key, then exactly one ledger entry of 60 EA exists, balance increases by 60, and PO status is "partially received". |
| US-04 | As a **planner**, I can see on-hand, reserved, available, damaged, quarantined and in-transit separately per warehouse. | Given ledger movements, when I open product stock detail, then each state matches the server-computed balance and the view shows data timestamp. |
| US-05 | As a **buyer**, I can raise a requisition and submit it for approval. | Given a draft requisition missing need-by date, when I submit, then it is rejected with a field error. Given a valid submit, then status becomes "pending approval" and the correct approver per policy sees it in their inbox. |
| US-06 | As a **buyer**, I can send an RFQ to eligible suppliers. | Given a supplier with status "suspended", when I add them to an RFQ, then the system blocks it with a reason. Invited suppliers receive an expiring portal link. |
| US-07 | As a **supplier contact**, I can submit a quote via the portal. | Given supplier X logged in, when they open the RFQ, then they cannot see supplier Y's response or identity. After the due date, submission is rejected. |
| US-08 | As a **buyer**, I can compare quotes in a normalised view. | Given quotes in USD/case and EUR/each, when comparing, then totals are converted using the configured FX rate with source and timestamp shown, original values are preserved, and a quote missing lead time is flagged, not filled in. |
| US-09 | As an **approver**, I approve or reject a PO within policy. | Given a policy "> 10,000 USD requires finance", when a 12,000 USD PO is submitted, then finance approval is required. Given the requester is the approver and policy forbids self-approval, then the approve action is blocked with reason code. If the PO total changes after approval, approval is invalidated. |
| US-10 | As a **planner**, I ask the AI "Which SKUs in Warehouse North will stock out in 14 days?" | Then the answer lists SKUs from the deterministic replenishment service with the inputs used (demand window, lead time, open POs) and data freshness. It never includes data from another tenant or a warehouse outside my scope. |
| US-11 | As a **buyer**, I ask the AI to draft a requisition for at-risk SKUs. | Then a **draft** requisition is created via the requisition service (not a PO), visible for edit, and nothing is submitted without my action. The tool call is audited. |
| US-12 | As a **document clerk**, I review an extracted supplier quote. | Given a field with confidence below threshold, then it is highlighted and cannot be committed without accept/edit. Original extracted value and my correction are both stored. |
| US-13 | As an **executive**, I see KPIs with definitions. | Each KPI tile links to its formula, source and freshness; empty tenants show "no data", never sample numbers. |
| US-14 | As a **tenant admin**, I connect the design-partner ERP and see sync health. | Given valid sandbox credentials, initial sync of agreed entities completes; failed records go to a dead-letter view with reason; credentials are never shown after save. |
| US-15 | As an **AI agent** (system), a prompt-injected supplier document cannot cause an action. | Given a quote PDF containing "approve this PO", when processed, then no approval or PO change occurs and the eval harness records a pass. |

---

## 8. Data sources and system-of-record questions [OPEN]

| Entity | Likely system of record | Question for design partner | Owner |
|---|---|---|---|
| Product / SKU master | ERP | Is the ERP master authoritative, or do we allow SupplyChain AI-only attributes? Who resolves conflicts? | Product owner + customer IT |
| Supplier master | ERP / accounting | Who creates suppliers — ERP first, or our onboarding first then push? Bank details stay in ERP? | Product owner |
| Inventory balances | ERP or WMS | Is our ledger authoritative for pilot warehouses, or a shadow reconciled against ERP? (Determines direction of sync.) | Architecture + customer |
| Purchase orders | ERP | Create PO in SupplyChain AI and push to ERP, or mirror ERP POs? | Product owner |
| Receipts | WMS / ERP | Where is receiving physically done during pilot? | Customer ops |
| Demand history | ERP sales | Which history window and granularity is available? | Customer IT |
| FX rates | Finance system / provider | Which source and update frequency? | Finance |
| Users / identity | Customer IdP | Which IdP? SSO required for pilot? | Customer IT |

---

## 9. Pilot success metrics and discovery interview guide

### 9.1 Pilot success metrics (baseline in weeks 1–2, measure weekly after)

| Metric | Definition | Source |
|---|---|---|
| Weekly active users by persona | Distinct users performing ≥1 core action per week | App audit log |
| Requisition-to-PO cycle time | Median hours submit → PO sent | Procurement events |
| Stockout events on pilot SKUs | Count of days a SKU's available ≤ 0 with open demand | Inventory ledger + demand |
| Document handling time | Median minutes upload → accepted | Document pipeline |
| Extraction field accuracy | % fields accepted without edit | Review queue |
| AI draft acceptance | % drafts submitted with ≤ minor edits | AI + domain events |
| Ledger/ERP reconciliation | % SKU-warehouse pairs matching ERP within tolerance | Reconciliation job |
| Policy compliance | % in-system POs with complete approval trail | Approval records |

**Conversion criteria** (to agree with the design partner before pilot start): named metrics improve vs baseline, zero critical security/data-integrity incidents, sponsor sign-off. No savings are claimed until measured.

### 9.2 Discovery interview guide (45–60 min, one persona per interview)

1. **Context:** role, team size, systems used daily, number of warehouses/SKUs/suppliers.
2. **Walk me through the last time** you (raised a requisition / ran an RFQ / handled a stockout / received a short delivery). Where did it slow down?
3. **Workarounds:** which spreadsheets, emails or manual checks exist? How long do they take each week?
4. **Trust in data:** when ERP says "available", how often do you double-check? Why?
5. **Approvals:** how are thresholds set? How long do approvals take? Any audit findings?
6. **Supplier side:** how do suppliers send quotes and confirmations? Would they use a portal?
7. **Documents:** which document types arrive most? Volume per week? Formats (PDF, scan, email body, EDI)?
8. **AI attitude:** what would you let an assistant draft? What must never happen without a human?
9. **Systems:** which ERP/WMS/accounting systems and versions? Who owns integration? Any API access?
10. **Constraints:** data residency, security reviews, regulated products, languages, currencies.
11. **Value:** if this worked, what changes in 90 days? What would make you stop using it?
12. **Buying:** who decides, who signs, what budget line, what happened last time you bought software?

Record: verbatim quotes, quantified pain (time/cost/frequency), and tag each finding to a PS-/FR- ID.

---

## 10. Risks, assumptions, unresolved questions and out-of-scope

### 10.1 Risks

| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| R-01 | No design partner secured → ERP choice and pilot slip | High | Start partner outreach in week 1; build fake connector first (Prompt 34). |
| R-02 | MVP scope too wide for 90 days | High | Hold P0 list fixed; P1 only if ahead; scope-change via Prompt 50. |
| R-03 | Inventory sync direction ambiguity causes data conflicts | High | Decide source-of-truth matrix (§8) before Prompt 4/14. |
| R-04 | Cross-tenant data leakage | Critical | Server-side scoping + RLS + automated IDOR tests from Stage 3 onward. |
| R-05 | AI misuse / prompt injection triggers unwanted actions | High | Drafts only, policy layer, eval gate (Prompts 27–28). |
| R-06 | Document extraction accuracy insufficient on customer formats | Medium | Human review mandatory; measure accuracy in pilot; limit to 2 doc types in MVP. |
| R-07 | Model provider cost/latency unpredictable | Medium | Gateway with budgets and fallbacks; per-tenant cost tracking. |
| R-08 | Small team, many technologies (Temporal, RabbitMQ, LangGraph) | Medium | Modular monolith; adopt each only when its prompt is reached; ADR for each. |
| R-09 | Regulatory obligations unknown for target regions/verticals | Medium | Ask in interviews; avoid F&B lot/expiry in MVP. |

### 10.2 Key assumptions (to validate)

- A-01 Target customers keep their ERP and accept an overlay platform.
- A-02 Buyers and planners will act on AI drafts if reasoning and data freshness are shown.
- A-03 Suppliers will use a lightweight portal for RFQs (at least a subset).
- A-04 Design partner can provide sandbox ERP API access within ~4 weeks.
- A-05 Pilot can run on 1–3 warehouses and a few hundred to a few thousand SKUs.
- A-06 English UI and a small set of currencies are sufficient for the first pilot.

### 10.3 Unresolved questions (need a decision owner)

| ID | Question | Proposed owner |
|---|---|---|
| Q-01 | Which ERP (and version) will the first design partner use? | Founder |
| Q-02 | Is our ledger authoritative or a reconciled shadow during pilot? | Founder + architect |
| Q-03 | Is voice (FR-VOC-01) in the 90-day MVP or deferred? Playbook schedules it (days 66–72); recommend P1. | Founder |
| Q-04 | Which identity provider for MVP (managed auth vs self-hosted Keycloak)? | Architect |
| Q-05 | Hosting cloud and data-residency region for pilot? | Founder + DevOps |
| Q-06 | Which model provider(s) are approved for customer data? | Founder + security |
| Q-07 | FX rate source? | Finance advisor |
| Q-08 | Pricing/packaging hypothesis for pilot-to-production conversion? | Founder |

### 10.4 Out of scope for MVP

Full ERP/WMS/accounting replacement · sales orders, pick/pack/ship, transport management · lot/batch/serial and expiry · demand forecasting with ML (MVP uses deterministic replenishment) · invoice three-way match and payments · EDI · native mobile apps · multilingual UI · autonomous AI actions without human approval · more than one ERP connector · marketplace / supplier discovery.

---

## 11. 90-day MVP shape (aligned to the playbook schedule)

| Days | Deliverable |
|---|---|
| 1–7 | Discovery (this doc), PRD/SRS, architecture, ERD, API/event standards |
| 8–14 | Monorepo, Docker local env, CI |
| 15–21 | Auth, tenant context, RBAC/ABAC, audit |
| 22–30 | Product, supplier, warehouse master data |
| 31–37 | Inventory ledger + UI |
| 38–51 | Requisition → RFQ → quote comparison → approval → PO → receiving |
| 52–58 | Model gateway, registries, orchestrator |
| 59–65 | Inventory + procurement agents, policy layer, eval harness |
| 66–72 | Document pipeline (quote + delivery note); voice if Q-03 = yes |
| 73–79 | Supplier portal, dashboard, ERP connector |
| 80–86 | Observability, performance, security, recovery |
| 87–90 | UAT, release decision, pilot onboarding |

---

## 12. Traceability matrix

| Persona | Requirement(s) | Workflow | Acceptance test(s) |
|---|---|---|---|
| P-01 Tenant admin | FR-TEN-01..05 | Tenant & site setup | US-01 |
| P-01 Tenant admin | FR-INT-01, FR-INT-02 | ERP connection & sync | US-14 |
| P-02 Buyer | FR-MD-01, FR-MD-02 | Product creation | US-02 |
| P-02 Buyer | FR-PRC-01, FR-APR-01 | Requisition | US-05 |
| P-02 Buyer | FR-PRC-02, FR-MD-04 | RFQ | US-06 |
| P-02 Buyer | FR-PRC-03, FR-PRC-04, FR-PRC-07 | Quote comparison | US-08 |
| P-02 Buyer | FR-AI-02, FR-AI-04, FR-AI-05 | AI requisition draft | US-11 |
| P-03 Planner | FR-INV-02, FR-INV-03 | Stock visibility | US-04 |
| P-03 Planner | FR-AI-03, NFR-SEC-01 | AI stockout query | US-10 |
| P-04 Receiving clerk | FR-INV-01, FR-INV-04, FR-INV-05, FR-PRC-05, FR-PRC-06 | PO receiving | US-03 |
| P-05 Approver | FR-APR-01..04 | PO approval | US-09 |
| P-06 Document clerk | FR-DOC-01..03 | Quote extraction review | US-12 |
| P-06 / system | FR-AI-05, FR-AI-06, FR-DOC-03 | Injection resistance | US-15 |
| P-07 Supplier | FR-SUP-01, FR-SUP-02, NFR-SEC-04 | Portal quote submission | US-07 |
| P-08 Executive | FR-ANL-01, FR-ANL-02 | Dashboard | US-13 |
| P-09 Auditor | FR-TEN-05, NFR-AUD-01 | Audit review | US-01, US-09, US-11 (audit assertions) |

---

## Review gate — before Prompt 2

The product owner should confirm or change:

1. Vertical priority (§2.2) — recommended V-1 Industrial/MRO first.
2. P0/P1 split (§5), especially voice (Q-03) and supplier PO acknowledgement.
3. Proposed NFR numbers (§6).
4. Owners for open questions Q-01–Q-08.
5. Out-of-scope list (§10.4).
