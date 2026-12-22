# SupplyChain AI — API standards (Prompt 5)

| | |
|---|---|
| Status | **DRAFT — awaiting review** (gate: Stage 1 complete → Prompt 6 repository bootstrap) |
| Version | 0.1 · 22 December 2026 |
| Inputs | [PRD/SRS §12](../02-prd-srs/prd-srs.md) · [Architecture](../03-architecture/architecture.md) · [Data model](../04-data-model/erd.md) |
| Companions | [Endpoint catalogue](endpoint-catalog.md) · [Event standards](events.md) · [OpenAPI common components](openapi/common.yaml) |

These rules apply to every HTTP API in SupplyChain AI: the internal API (`/api/v1`), the supplier portal API (`/portal/v1`), the AI tool API (`/api/v1/ai`), inbound webhooks (`/webhooks/v1`), and internal service endpoints (`/internal/v1`). A reviewer should reject any endpoint that breaks a rule here without an ADR.

---

## 1. Contract-first and versioning

| Rule | Detail |
|---|---|
| Source of truth | FastAPI generates OpenAPI 3.1 from Pydantic models; the generated `openapi.json` is committed and **diffed in CI**. Breaking changes fail CI unless the PR is labelled `api-breaking` and approved by the API owner. |
| Shared components | Errors, pagination, headers and common schemas come from [openapi/common.yaml](openapi/common.yaml) (mirrored as Pydantic models in `scai.shared.api`). |
| URL versioning | Major version in the path: `/api/v1/...`. A new major version is only created for breaking changes that cannot be made additive; old versions get ≥ 6 months deprecation once customers integrate directly (MVP: only our own clients). |
| Non-breaking changes | Adding optional request fields, response fields, endpoints, enum values in responses (clients must tolerate unknown enum values and fields). |
| Breaking changes | Removing/renaming fields, changing types or meaning, adding required request fields, tightening validation, changing status codes, removing enum values. |
| Deprecation | `Deprecation` and `Sunset` response headers + `deprecated: true` in OpenAPI. |
| Naming | Paths: plural kebab-case nouns (`/purchase-orders`). JSON fields: `snake_case`. Enum values: `snake_case`. IDs: `id` and `<entity>_id`. Timestamps end in `_at` (RFC 3339 UTC, `Z`); dates end in `_date` (ISO `YYYY-MM-DD`). |
| Operation IDs | `<resource>_<action>` in snake_case (e.g. `purchase_order_submit`). These become TypeScript client method names. |

## 2. Authentication and authorization

### 2.1 Authentication per surface

| Surface | Prefix | Credential | Audience |
|---|---|---|---|
| Internal web (via Next.js BFF) | `/api/v1` | `Authorization: Bearer <access token>` sent by the BFF server; browser holds only an httpOnly session cookie | `scai-api` |
| Supplier portal (via BFF) | `/portal/v1` | Bearer token from the portal OIDC client | `scai-portal` |
| AI engine tool calls | `/api/v1/ai` | On-behalf-of token for the user (token exchange) + service identity | `scai-ai` |
| Internal workers | `/internal/v1` | Service-to-service token (workload identity / mTLS in cloud); never reachable from the public load balancer | `scai-internal` |
| ERP webhooks | `/webhooks/v1/{integration_id}` | HMAC signature (§9); no user token | — |

Tokens are validated for signature (JWKS), `iss`, `aud`, `exp`, `nbf`, and `iat` against `membership.sessions_revoked_at`.

### 2.2 Tenant context
- **Never** in the path, query, headers or body. The API derives it from token claims + an active membership (ADR-0010).
- Request bodies containing `tenant_id` are rejected with `400 UNKNOWN_FIELD` (schemas use `extra = "forbid"`).
- A user in several tenants switches tenant by re-authenticating with a different organization; there is no `X-Tenant-Id` header.

### 2.3 Permissions and scope
- Every endpoint declares a **permission** `resource:action` (from the `permission` table) and an access kind **R** (read) or **W** (write: anything that changes state). The [endpoint catalogue](endpoint-catalog.md) lists both for every endpoint, and the OpenAPI operation carries `x-permission` and `x-access: read|write`.
- Each endpoint also declares its **scope resolver** (`x-scope`): which field of the resource determines its legal entity / site / warehouse (e.g. `purchase_order.delivery_warehouse_id`). The authz layer checks the caller's role assignments against it (RBAC + ABAC).
- **List endpoints filter by scope in the query**; they never return out-of-scope rows and never reveal their count.
- **Out-of-scope or other-tenant single resources return `404 NOT_FOUND`**, not `403`, so existence is not disclosed. `403 FORBIDDEN` is used only when the caller can see the resource but lacks the action (e.g. can read a PO but not approve it).
- A test is generated per endpoint from the catalogue: unauthenticated → 401, wrong role → 403/404, other tenant → 404, out-of-scope → 404 (Prompt 9).

## 3. Resource and command design

| Rule | Detail |
|---|---|
| CRUD-ish for master data | `GET /products`, `POST /products`, `GET /products/{id}`, `PATCH /products/{id}` (JSON Merge Patch, RFC 7396). |
| **State changes are commands** | `POST /requisitions/{id}:submit`, `:approve`, `:cancel` … (Google AIP-style custom methods). `status` is **read-only** in every schema; a PATCH containing `status` is rejected. |
| No raw-balance writes | Inventory changes only through movement commands (`/stock-movements:receive` etc.). There is no `PATCH /stock-balances`. |
| No generic "update anything" | Fields that are material for approval can only change while the document is `draft`, or through an explicit `:revise` command that creates a new revision (PO). |
| Sub-resources | Lines are managed through the parent: `POST /requisitions/{id}/lines`, `PATCH /requisitions/{id}/lines/{line_id}`, or replaced wholesale on draft via `PUT /requisitions/{id}/lines`. |
| Deletion | `DELETE` only for draft-only or configuration objects (e.g. role assignments, draft lines). Master data uses `:archive`. |
| Computed results | Deterministic calculations are read endpoints or snapshot-creating commands (`POST /rfqs/{id}/comparisons` creates an immutable comparison). |
| Long operations | Return `202 Accepted` with an `Operation` resource (`GET /operations/{id}`) for document processing, imports and sync jobs. |
| Response for commands | `200` with the updated resource (including new `version` and `status`), or `202` with an Operation. |

## 4. Pagination, filtering, sorting and search

| Concern | Standard |
|---|---|
| Pagination | **Cursor**-based. Request: `?limit=50&cursor=<opaque>`; `limit` 1–200, default 50. Response: `{ "data": [...], "page": { "next_cursor": "…" \| null, "limit": 50 } }`. Cursors are opaque, signed, encode sort keys + filter hash, expire after 24 h, and are rejected if filters change (`400 INVALID_CURSOR`). No total counts by default; `?include=total_estimate` returns an estimate where cheap. |
| Filtering | Explicit, documented query params per endpoint: equality `status=approved`, multi-value `status=approved,sent`, ranges `created_at_gte=…&created_at_lt=…`, `need_by_date_lte=…`, references `supplier_id=…`. Unknown params → `400 UNKNOWN_PARAMETER`. No generic filter language in MVP. |
| Sorting | `sort=-created_at,po_number` (prefix `-` = descending). Each endpoint documents its allowed sort fields (index-backed only). A unique tiebreaker (`id`) is always appended. |
| Search | `q=` free text on documented fields (e.g. product SKU/name/barcode via trigram). Min 2 chars; max 100. |
| Sparse responses | `fields=` not supported in MVP. Expansion via `?expand=lines,supplier` only where documented. |

## 5. Validation and error schema

### 5.1 Validation
- Pydantic models with `extra="forbid"`, explicit types and constraints mirrored from the data dictionary.
- **Decimals are JSON strings** (`"quantity": "12.500000"`, `"unit_price": "1.900000"`) to avoid float loss in JavaScript. Pattern `^-?\d{1,14}(\.\d{1,6})?$` (money totals ≤ 4 dp). Never JSON numbers for quantity or money.
- Every quantity is paired with a UOM (`uom_code` in requests, `uom: {id, code}` in responses); every amount with `currency`.
- Business validation (state, scope, eligibility, stock) happens in domain services and returns `409`/`422` with specific codes.

### 5.2 Error response (RFC 9457-compatible)

```json
{
  "type": "https://docs.supplychain.ai/errors/insufficient-stock",
  "title": "Insufficient stock",
  "status": 409,
  "code": "INSUFFICIENT_STOCK",
  "detail": "Available quantity at WH1-A-03-R2-B05 is 5.000000 EA; requested 6.000000 EA.",
  "errors": [
    { "field": "lines[0].quantity", "code": "INSUFFICIENT_STOCK", "message": "Exceeds available quantity." }
  ],
  "correlation_id": "01JFZ8X3Q4M7K2N9P5R6S8T0VW",
  "retryable": false
}
```

Content type `application/problem+json`. `detail` must not leak other tenants' data, secrets, SQL, stack traces or data outside the caller's scope.

### 5.3 Status codes

| Status | When | Example codes |
|---|---|---|
| 400 | Malformed request, unknown field/param, bad cursor | `VALIDATION_ERROR`, `UNKNOWN_FIELD`, `INVALID_CURSOR` |
| 401 | Missing/invalid/revoked token | `UNAUTHENTICATED` |
| 403 | Visible resource, action not permitted | `FORBIDDEN`, `SELF_APPROVAL_FORBIDDEN` |
| 404 | Not found, other tenant, out of scope | `NOT_FOUND` |
| 409 | State or concurrency conflict | `INVALID_STATE_TRANSITION`, `VERSION_CONFLICT`, `INSUFFICIENT_STOCK`, `DUPLICATE_CODE`, `IDEMPOTENCY_IN_PROGRESS` |
| 412 | `If-Match` version is stale | `VERSION_CONFLICT` (see §6.2) |
| 413 | Upload too large | `PAYLOAD_TOO_LARGE` |
| 415 | Unsupported media type | `UNSUPPORTED_MEDIA_TYPE` |
| 422 | Semantically invalid business input | `PRODUCT_INACTIVE`, `NEED_BY_IN_PAST`, `UOM_NOT_ALLOWED`, `SUPPLIER_NOT_APPROVED`, `OVER_RECEIPT`, `SELECTION_REASON_REQUIRED`, `IDEMPOTENCY_KEY_REUSED`, `NO_FX_RATE` |
| 428 | Required precondition header missing | `IDEMPOTENCY_KEY_REQUIRED`, `IF_MATCH_REQUIRED` |
| 429 | Rate limited | `RATE_LIMITED` (+ `Retry-After`) |
| 500 | Unexpected | `INTERNAL_ERROR` (generic message only) |
| 502/503/504 | Dependency down/timeout | `DEPENDENCY_UNAVAILABLE`, `TIMEOUT` (`retryable: true`) |

The full list of error codes is a registry in `scai.shared.errors` and is exported into OpenAPI as an enum; adding a code is non-breaking, changing meaning is breaking.

## 6. Idempotency and optimistic concurrency

### 6.1 Idempotency-Key
- Header `Idempotency-Key: <client-generated UUID or ≤ 128 printable chars>`.
- **Required (428 if missing)** on: all stock movement commands, receipt post/reverse, PO `:submit`/`:send`/`:revise`/`:cancel`, approval `:approve`/`:reject`, quotation `:submit`, RFQ `:issue`, document upload, AI tool execution, all `POST` creates initiated by AI or integrations.
- **Accepted (optional)** on every other `POST`.
- Semantics: key is scoped to `(tenant, principal, key)`; stored in the same transaction as the effect (data dictionary `idempotency_key`). Same key + same request hash → replay the stored status and body with header `Idempotent-Replayed: true`. Same key + different hash → `422 IDEMPOTENCY_KEY_REUSED`. Same key while the first request is still running → `409 IDEMPOTENCY_IN_PROGRESS` (`retryable: true`). Keys expire after 24 h.
- Integration and workflow callers use deterministic keys (`integration:{id}:{entity}:{external_id}:{external_version}`, `wf:{workflow_id}:{activity}`).

### 6.2 Optimistic concurrency
- Every mutable resource returns `ETag: "v{version}"` and includes `"version": n` in the body.
- `PATCH`, `PUT`, `DELETE` and commands on mutable aggregates **require** `If-Match: "v{n}"` (428 `IF_MATCH_REQUIRED` if missing; 412 `VERSION_CONFLICT` if stale). Response to 412 includes the current version so clients can refetch and show a merge prompt.
- Stock movement commands do not use `If-Match` (they lock rows server-side and use idempotency instead).

## 7. Correlation IDs and audit metadata

| Header | Direction | Rule |
|---|---|---|
| `X-Correlation-Id` | Request (optional) / Response (always) | ULID or UUID ≤ 64 chars; generated if absent or invalid; propagated to logs, traces (as attribute), outbox events, Temporal workflow memo and AI runs. |
| `traceparent` / `tracestate` | Both | W3C Trace Context; OpenTelemetry. |
| `X-Request-Source` | Request (BFF/worker only) | `web`, `portal`, `worker`, `integration`, `ai`; recorded in audit `source`. Ignored from untrusted callers. |
| `X-Client-Version` | Request | Web app build id, for support; not used for authorization. |

Audit metadata is **not** supplied by clients. The server records actor, tenant, on-behalf-of (AI), source, IP hash, correlation id and change summary in the same transaction (PRD §11.3). Resources expose read-only `created_at/by`, `updated_at/by`, `version`.

## 8. Rate limits and upload limits

| Limit (proposed) | Value | Response |
|---|---|---|
| Internal API per user | 300 requests / min, burst 60 | 429 + `Retry-After`, `RateLimit-Limit`, `RateLimit-Remaining`, `RateLimit-Reset` headers |
| Internal API per tenant | 3,000 requests / min | 429 |
| Portal per supplier user | 60 requests / min | 429 |
| Portal invitation accept attempts | 10 / hour per IP | 429 |
| AI chat per user | 20 requests / min; tenant monthly budget (tenant_ai_policy) | 429 `RATE_LIMITED` or `402`-style `AI_BUDGET_EXCEEDED` returned as 429 with code |
| AI tool calls per run | ≤ 8; ≤ 60/min per user | 429 `TOOL_BUDGET_EXCEEDED` |
| Webhooks per integration | 600 / min | 429 |
| Request body (JSON) | 1 MiB | 413 |
| Upload file | 20 MiB, ≤ 50 pages, types PDF/PNG/JPEG/TIFF (sniffed) | 413 / 415 |
| Uploads per tenant | 500 / hour | 429 |
| List page size | ≤ 200 | 400 |
| Bulk import file (MVP+) | 10 MiB / 50,000 rows | 413 |

Limits are tenant-configurable only by platform operators. Rate-limit counters live in Redis; on Redis failure, per-instance in-memory limits apply (ADR-0012).

**Uploads**: `multipart/form-data` to `POST /documents` with fields `file`, `doc_type`, optional `resource_type`/`resource_id` link. The API streams to object storage, computes SHA-256, sniffs MIME type, returns `202` with the document (`status: scanning`). Downloads: `GET /documents/{id}/versions/{v}/download-url` returns a signed URL valid ≤ 5 minutes after an authorization check.

## 9. Webhooks (inbound) — signature and replay protection

| Rule | Detail |
|---|---|
| Endpoint | `POST /webhooks/v1/{integration_id}`; unguessable integration id; only enabled when the connector declares webhook capability. |
| Signature | Header `X-SCAI-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, t + "." + raw_body)>`. Where an ERP has its own scheme, the adapter implements `verify_webhook` with equivalent strength; secret stored in the secrets manager. |
| Timestamp tolerance | Reject if `|now − t| > 300 s` (`401 WEBHOOK_TIMESTAMP_OUT_OF_RANGE`). |
| Replay | Store `(integration_id, delivery_id or signature)` for 24 h; duplicates return `200` without reprocessing. |
| Processing | Verify → persist raw payload reference (object storage, redacted) → enqueue sync work → `202` within 2 s. Never process business changes inline. |
| Constant-time comparison; body read raw before JSON parsing. Secrets rotated with a 24 h overlap (two active secrets). |

**Outbound webhooks** (to customer systems) are `FUT`; when added they use the same signature scheme from our side.

## 10. Endpoint security checklist (every endpoint)

1. Permission + access kind + scope resolver declared (`x-permission`, `x-access`, `x-scope`).
2. Tenant derived from context; no tenant input accepted.
3. Request schema forbids unknown fields; decimals as strings; UOM/currency explicit.
4. Writes call a domain service command — never a repository directly from the router.
5. Idempotency and `If-Match` per §6.
6. Audit event recorded for writes and denied attempts.
7. Response contains only fields the caller may see (portal schemas are separate, narrower models).
8. Rate-limit class assigned.
9. Tests: authz matrix, tenant isolation, validation, happy path, conflict path.

## 11. Generated TypeScript client conventions

| Rule | Detail |
|---|---|
| Generator | `openapi-typescript` for types + a thin typed fetch wrapper (`openapi-fetch`) in `packages/api-client`. Regenerated by `pnpm api:generate` from the committed `openapi.json`; CI fails if the generated client is stale. |
| Usage | Only server code (Next.js server components, route handlers, server actions) imports the internal client; the portal uses a separate generated client from the portal spec. Browser code never calls `/api/v1` directly. |
| Decimals | Decimal fields are typed as a branded `DecimalString`; formatting via `packages/shared-types` helpers using a decimal library (`decimal.js`). No `Number()` conversion for quantities or money. |
| Errors | Client returns a discriminated union `{ data } \| { error: Problem }`; `Problem.code` is a string-literal union generated from the error registry. |
| Headers | Wrapper adds `X-Correlation-Id`, `traceparent`, generates `Idempotency-Key` for command calls (stable across retries of the same user action), and sends `If-Match` from the resource's `version`. |
| Retries | Automatic retry only for `retryable: true` errors and network failures, same idempotency key, max 3, exponential backoff with jitter. |
| Python client | `ai-engine` uses a generated Python client (`openapi-python-client`) for the AI tool API only. |

## 12. Examples

### 12.1 Submit a requisition

```http
POST /api/v1/requisitions/0193f1c2-7b4e-7c1a-9a2b-5d6e7f8a9b0c:submit HTTP/1.1
Authorization: Bearer eyJ…
If-Match: "v3"
Idempotency-Key: 6f1d1c9e-1a2b-4c3d-9e8f-001122334455
X-Correlation-Id: 01JFZ8X3Q4M7K2N9P5R6S8T0VW
```
```http
HTTP/1.1 200 OK
ETag: "v4"
X-Correlation-Id: 01JFZ8X3Q4M7K2N9P5R6S8T0VW
Content-Type: application/json

{
  "id": "0193f1c2-7b4e-7c1a-9a2b-5d6e7f8a9b0c",
  "requisition_number": "REQ-2027-000123",
  "status": "pending_approval",
  "version": 4,
  "need_by_date": "2027-01-20",
  "delivery_warehouse": { "id": "0193…", "code": "WH1" },
  "approval": { "request_id": "0193…", "status": "pending", "current_step_no": 1 },
  "lines": [
    { "line_no": 1, "product": { "id": "0193…", "sku": "BRG-6204" },
      "quantity": "10.000000", "uom": { "code": "CS" }, "quantity_base": "120.000000",
      "base_uom": { "code": "EA" } }
  ]
}
```

### 12.2 Receive stock against a PO (command with idempotency)

```http
POST /api/v1/receipts/0193aa…:post HTTP/1.1
Idempotency-Key: rcpt-post-0193aa…-1
If-Match: "v2"
```
Replay of the same request returns the same `200` body with `Idempotent-Replayed: true`; a different body with the same key returns `422 IDEMPOTENCY_KEY_REUSED`.

### 12.3 Validation error

```json
{
  "type": "https://docs.supplychain.ai/errors/validation-error",
  "title": "Validation error",
  "status": 422,
  "code": "VALIDATION_ERROR",
  "errors": [
    { "field": "need_by_date", "code": "NEED_BY_IN_PAST", "message": "Must be today or later in warehouse time (Europe/Berlin)." },
    { "field": "lines[1].uom_code", "code": "UOM_NOT_ALLOWED", "message": "PAL is not a unit of BRG-6204." }
  ],
  "correlation_id": "01JFZ9…",
  "retryable": false
}
```

### 12.4 List with cursor

```http
GET /api/v1/purchase-orders?status=sent,partially_received&supplier_id=0193…&sort=-created_at&limit=2
```
```json
{ "data": [ { "id": "…", "po_number": "PO-2027-000045", "status": "sent", "total_amount": "10450.0000", "currency": "USD", "version": 5 },
            { "id": "…", "po_number": "PO-2027-000041", "status": "partially_received", "total_amount": "880.5000", "currency": "USD", "version": 9 } ],
  "page": { "next_cursor": "eyJrIjpbIjIwMjctMDEtMDVUMTA6MDA6MDBaIiwiMDE5MyJdLCJoIjoiYTFiMiJ9.sig", "limit": 2 } }
```

## Review gate — Stage 1 complete

Please confirm: decimals as JSON strings, `404` for out-of-scope resources, command-style state transitions (`:submit`), the list of endpoints requiring `Idempotency-Key`, and the proposed rate/upload limits in §8. After this gate the playbook moves to Stage 2 (Prompt 6 — monorepo bootstrap), which is the first prompt that writes code.
