# SupplyChain AI — Endpoint catalogue (Prompt 5)

Status: **DRAFT — awaiting review**. Rules: [api-standards.md](api-standards.md). Release tags follow the PRD (`MVP`, `MVP+`).

**Columns**
- **A** — access kind: `R` read, `W` write (changes state).
- **Permission** — `resource:action` code checked by authz (becomes `x-permission`).
- **Scope** — the resource field the caller's role assignment must cover (`x-scope`): `T` tenant-wide, `LE` legal entity, `S` site, `WH` warehouse, `own` = caller's own record, `sup` = caller's supplier (portal).
- **Idem** — `req` Idempotency-Key required, `opt` optional, `—` not applicable. **IfM** — `If-Match` required (`✔`).
- Prefix `/api/v1` unless stated.

**Implemented so far (Prompts 9–10):** audit events (list, get, export), tenant settings (get, patch retention). From Prompt 9: `/me`, `/me/permissions`, `/me:revoke-sessions`, `/tenant`, legal entities, sites, `/users` (list, deactivate, reactivate, revoke sessions), role assignments, `/roles`. Idempotency-Key enforcement arrives with the `idempotency_key` table (Prompt 10).

No endpoint writes balances, ledger rows, approval outcomes or statuses directly; every write goes through a domain command.

---

## 1. Session and tenant context

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/me` | R | (authenticated) | own | — | | MVP | User, tenant, roles + scopes, feature flags, AI enabled flag |
| GET | `/me/permissions` | R | (authenticated) | own | — | | MVP | Effective permission × scope list for UI gating (UI gating is convenience; server still checks) |
| POST | `/me:revoke-sessions` | W | (authenticated) | own | — | | MVP | "Sign out everywhere": tokens issued before now stop working (added in Prompt 9) |
| GET | `/tenant` | R | `tenant:read` | T | — | | MVP | Tenant profile and non-secret settings |
| GET | `/tenant/settings` | R | `tenant:read` | T | — | | MVP | Settings with ETag (added in Prompt 10) |
| PATCH | `/tenant/settings` | W | `tenant:configure` | T | opt | ✔ | MVP | FR-TEN-07 settings; Prompt 10 implements `audit_retention_days` |
| GET/POST | `/legal-entities` | R/W | `org:read` / `org:manage` | T | opt | | MVP | |
| GET/PATCH | `/legal-entities/{id}` | R/W | `org:read` / `org:manage` | LE | opt | ✔ | MVP | |
| POST | `/legal-entities/{id}:archive` | W | `org:manage` | LE | opt | ✔ | MVP | Blocked if active sites |
| GET/POST | `/sites` | R/W | `org:read` / `org:manage` | S | opt | | MVP | |
| GET/PATCH | `/sites/{id}` | R/W | `org:read` / `org:manage` | S | opt | ✔ | MVP | |
| POST | `/sites/{id}:archive` | W | `org:manage` | S | opt | ✔ | MVP | Added in Prompt 9 |
| GET | `/users` | R | `user:read` | T | — | | MVP | Memberships of tenant |
| POST | `/invitations` | W | `user:invite` | T | opt | | MVP | Internal users with proposed role assignments |
| POST | `/invitations/{id}:revoke` | W | `user:invite` | T | opt | | MVP | |
| POST | `/users/{membership_id}:deactivate` | W | `user:manage` | T | req | ✔ | MVP | Revokes sessions (FR-TEN-04) |
| POST | `/users/{membership_id}:reactivate` | W | `user:manage` | T | req | ✔ | MVP | |
| POST | `/users/{membership_id}:revoke-sessions` | W | `user:manage` | T | opt | | MVP | Ends every session of a member (added in Prompt 9) |
| GET | `/users/{membership_id}/role-assignments` | R | `user:read` | T | — | | MVP | |
| POST | `/users/{membership_id}/role-assignments` | W | `role:assign` | T | req | | MVP | Cannot assign to self (`SELF_GRANT_FORBIDDEN`) |
| DELETE | `/users/{membership_id}/role-assignments/{id}` | W | `role:assign` | T | req | | MVP | |
| GET | `/roles` | R | `role:read` | T | — | | MVP | System roles + permissions |
| GET/POST | `/teams`, PATCH `/teams/{id}`, POST/DELETE `/teams/{id}/members` | R/W | `team:read` / `team:manage` | T | opt | ✔ (PATCH) | MVP | |
| GET | `/audit-events` | R | `audit:read` | T | — | | MVP | Filters: actor_id, resource_type, resource_id, action (exact or `prefix.*`), outcome, source, occurred_at range |
| GET | `/audit-events/{id}` | R | `audit:read` | T | — | | MVP | Added in Prompt 10 |
| GET | `/audit-events:export` | R | `audit:read` | T | — | | MVP | CSV/NDJSON, ≤ 366 days and 50,000 rows, audited (added in Prompt 10) |
| GET | `/fx-rates` | R | `fx:read` | T | — | | MVP | |
| POST | `/fx-rates` | W | `fx:manage` | T | opt | | MVP | New dated rate; rates are never edited, only superseded |
| GET | `/operations/{id}` | R | (owner of operation) | own | — | | MVP | Long-running operation status |

## 2. Catalog

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/uoms` | R | `catalog:read` | T | — | | MVP | |
| POST | `/uoms` | W | `catalog:manage` | T | opt | | MVP | |
| GET / PATCH | `/uoms/{id}` | R/W | `catalog:read` / `catalog:manage` | T | | ✔ (PATCH) | MVP | `decimal_places` cannot decrease while used |
| POST | `/uoms/{id}:archive` | W | `catalog:manage` | T | | ✔ | MVP | Blocked while non-archived products use it (added in Prompt 11) |
| GET | `/categories` | R | `catalog:read` | T | — | | MVP | `?parent_id=`, `?roots_only=`, `?include_archived=`; depth-first (tree) order. `GET /categories/{id}` adds `effective_attribute_schema` (built instead of `expand=children`) |
| POST / PATCH | `/categories`, `/categories/{id}` | W | `catalog:manage` | T | opt | ✔ (PATCH) | MVP | Attribute schema edits that invalidate products are rejected |
| POST | `/categories/{id}:archive` | W | `catalog:manage` | T | opt | ✔ | MVP | Blocked if active products |
| GET | `/products` | R | `catalog:read` | T | — | | MVP | `q` (SKU or name contains), `category_id` (includes subcategories), `status` (repeatable; default active+inactive), `barcode` (exact); sort `sku`, `name`, `-updated_at` (keyset cursor). `supplier_id` arrives in Prompt 12 |
| POST | `/products` | W | `product:create` | T | opt | | MVP | Includes base UOM; alternates via sub-resource |
| GET | `/products/{id}` | R | `catalog:read` | T | — | | MVP | Always includes `uoms` and `barcodes`; `suppliers` arrive in Prompt 12 |
| PATCH | `/products/{id}` | W | `product:update` | T | opt | ✔ | MVP | `base_uom` immutable after use (`UOM_FACTOR_LOCKED`) |
| POST | `/products/{id}:deactivate` / `:activate` / `:archive` | W | `product:update` | T | opt | ✔ | MVP | |
| GET/POST | `/products/{id}/uoms` | R/W | `catalog:read` / `product:update` | T | | ✔ (POST) | MVP | Unit changes take and bump the **product's** version and return the product |
| PATCH/DELETE | `/products/{id}/uoms/{uom_id}` | W | `product:update` | T | | ✔ | MVP | `uom_id` is the unit's id. Factor change or removal rejected when locked (`UOM_FACTOR_LOCKED`) |
| POST/DELETE | `/products/{id}/barcodes[/{barcode_id}]` | W | `product:update` | T | opt | | MVP | |
| POST | `/products/{id}:convert-quantity` | R | `catalog:read` | T | — | | MVP | Pure calculation (POST for body); returns exact decimal |
| POST | `/product-imports` | W | `catalog:manage` | T | req | | MVP+ | `202` Operation; `?dry_run=true` |

## 3. Suppliers

As built in Prompt 12 ([suppliers.md](../engineering/suppliers.md)). Contacts, addresses and categories take `If-Match` with the **supplier's** version and return the supplier.

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/suppliers` | R | `supplier:read` | T | — | | MVP | `q` (code/legal/trading name), `status` (repeatable; default all but archived), `category_id`, `country`; sort `code`, `legal_name`, `-updated_at` |
| POST | `/suppliers` | W | `supplier:create` | T | opt | | MVP | Creates `draft`. `409 POSSIBLE_DUPLICATE` lists candidates; resend with `acknowledge_duplicates` + `duplicate_reason` |
| POST | `/suppliers:check-duplicates` | R | `supplier:read` | T | — | | MVP | Candidates for a name/identifiers being entered |
| GET / PATCH | `/suppliers/{id}` | R/W | `supplier:read` / `supplier:update` | T | | ✔ (PATCH) | MVP | Always includes contacts, addresses, categories. PATCH refused while pending approval or archived |
| POST | `/suppliers/{id}:submit` / `:revise` | W | `supplier:update` | T | | ✔ | MVP | Submit enforces required identifier fields |
| POST | `/suppliers/{id}:approve` / `:reject` / `:reinstate` | W | `supplier:approve` | T | | ✔ | MVP | Reject needs `reason`; not by the submitter (`SELF_APPROVAL_FORBIDDEN`) |
| POST | `/suppliers/{id}:suspend` / `:archive` | W | `supplier:manage_status` | T | | ✔ | MVP | Suspend needs `reason` |
| POST / PATCH / DELETE | `/suppliers/{id}/contacts[/{contact_id}]` | W | `supplier:update` | T | | ✔ | MVP | One primary contact |
| POST / PATCH / DELETE | `/suppliers/{id}/addresses[/{address_id}]` | W | `supplier:update` | T | | ✔ | MVP | One default per type |
| POST / DELETE | `/suppliers/{id}/categories[/{category_id}]` | W | `supplier:update` | T | | ✔ | MVP | Approval covers subcategories |
| GET / POST | `/suppliers/{id}/products` | R/W | `supplier:read` / `supplier:update` | T | opt (POST) | | MVP | Cross-references |
| PATCH | `/suppliers/{id}/products/{crossref_id}` | W | `supplier:update` | T | | ✔ (own version) | MVP | `last_quoted_*` read-only |
| GET | `/products/{id}/suppliers` | R | `supplier:read` | T | — | | MVP | Preferred first; `GET /products?supplier_id=` filters products (§2) |
| GET | `/suppliers/{id}/scorecard` | R | `supplier:read` | T | — | | MVP | Up to 24 periods |
| GET / PUT | `/supplier-identifier-fields` | R/W | `supplier:read` / `tenant:configure` | T | | ✔ (PUT) | MVP | Replaces the whole list |
| GET | `/portal/v1/supplier` | R | `supplier_profile:read` | own | — | | MVP | Own supplier only; no internal fields |
| POST / PATCH / DELETE | `/portal/v1/supplier/contacts[/{id}]`, `/portal/v1/supplier/addresses[/{id}]` | W | `supplier_profile:update` | own | | ✔ | MVP | Own supplier only |
| POST | `/suppliers/{id}/contacts/{contact_id}:invite-to-portal`, `/suppliers/{id}/portal-users…` | W | `supplier:invite_portal` | T | req | | MVP | **Prompt 32** (portal) |
| GET/POST | `/suppliers/{id}/contracts` | R/W | `contract:read` / `contract:manage` | T | opt | | MVP+ | |

## 4. Warehouses and locations

Built in Prompt 13 ([warehouses.md](../engineering/warehouses.md)). Status commands take `If-Match`, which already makes a retry safe, so they are not idempotency-keyed (changed from "req" at implementation, like suppliers and products).

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/warehouses` | R | `warehouse:read` | WH | — | | MVP | Only in-scope warehouses; `q`, `status` (default active + inactive), `site_id`; sorted by code |
| POST | `/warehouses` | W | `warehouse:manage` | S | opt | | MVP | Creates default receiving, quarantine and transit locations; code never changes |
| GET/PATCH | `/warehouses/{id}` | R/W | `warehouse:read` / `warehouse:manage` | WH | | ✔ | MVP | PATCH: name, timezone |
| POST | `/warehouses/{id}:deactivate` / `:reactivate` / `:archive` | W | `warehouse:manage` | WH | | ✔ | MVP | Deactivate and archive blocked with stock (`WAREHOUSE_HAS_STOCK`) |
| GET | `/warehouses/{id}/locations` | R | `warehouse:read` | WH | — | | MVP | `parent_id`, `top_level`, `level`, `q` (path or name), `is_active`; sorted by path |
| POST | `/warehouses/{id}/locations` | W | `location:manage` | WH | opt | | MVP | Parent ranks above child |
| POST | `/warehouses/{id}/locations:bulk-create` | W | `location:manage` | WH | opt | | MVP | Up to 200 numbered locations, all or nothing (added in Prompt 13) |
| GET/PATCH | `/warehouses/{id}/locations/{loc_id}` | R/W | `warehouse:read` / `location:manage` | WH | | ✔ | MVP | Code or parent change blocked once used (`LOCATION_REFERENCED`); paths below are recomputed |
| POST | `/warehouses/{id}/locations/{loc_id}:deactivate` / `:reactivate` | W | `location:manage` | WH | | ✔ | MVP | Deactivate requires zero balance (`LOCATION_HAS_STOCK`) and inactive children |
| DELETE | `/warehouses/{id}/locations/{loc_id}` | W | `location:manage` | WH | | ✔ | MVP | Only never-used, childless, non-system locations (added in Prompt 13) |
| GET | `/warehouses/{id}/access` | R | `user:read` | WH | — | | MVP | Internal role assignments that reach the warehouse (added in Prompt 13; identity module) |

## 5. Inventory

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/stock-balances` | R | `inventory:read` | WH | — | | MVP | Filters `product_id`, `warehouse_id`, `location_id`, `stock_state`, `q`; grouped views `?group_by=product,warehouse`. Includes `last_posted_at` freshness |
| GET | `/products/{id}/stock` | R | `inventory:read` | WH | — | | MVP | By warehouse/location/state; on-hand, reserved, available, damaged, quarantined, in-transit separately |
| GET | `/stock-movements` | R | `inventory:read` | WH | — | | MVP | History; filters by product, warehouse, type, posted_at range, source |
| GET | `/stock-movements/{id}` | R | `inventory:read` | WH | — | | MVP | With ledger entries |
| POST | `/stock-movements:receive-unplanned` | W | `inventory:receive` | WH | req | | MVP | Non-PO receipt; reason required |
| POST | `/stock-movements:issue` | W | `inventory:issue` | WH | req | | MVP | Reason required |
| POST | `/stock-movements:change-state` | W | `inventory:change_state` | WH | req | | MVP | e.g. available → damaged |
| POST | `/stock-movements/{id}:reverse` | W | `inventory:reverse` | WH | req | | MVP | Reason required; once only |
| GET/POST | `/stock-adjustments` | R/W | `inventory:read` / `inventory:adjust` | WH | req (POST) | | MVP | Create draft |
| POST | `/stock-adjustments/{id}:submit` | W | `inventory:adjust` | WH | req | ✔ | MVP | Posts or routes to approval (FR-INV-07) |
| POST | `/stock-adjustments/{id}:cancel` | W | `inventory:adjust` | WH | req | ✔ | MVP | |
| GET/POST | `/stock-transfers` | R/W | `inventory:read` / `inventory:transfer` | WH (source) | req (POST) | | MVP | |
| POST | `/stock-transfers/{id}:dispatch` | W | `inventory:transfer` | WH (source) | req | ✔ | MVP | transfer_out → in_transit |
| POST | `/stock-transfers/{id}:receive` | W | `inventory:transfer` | WH (destination) | req | ✔ | MVP | transfer_in, partial allowed |
| POST | `/stock-transfers/{id}:cancel` | W | `inventory:transfer` | WH (source) | req | ✔ | MVP | Only before dispatch |
| GET/POST | `/stock-reservations` | R/W | `inventory:read` / `inventory:reserve` | WH | req (POST) | | MVP | |
| POST | `/stock-reservations/{id}:release` | W | `inventory:reserve` | WH | req | ✔ | MVP | Partial quantity allowed |
| POST | `/replenishment:calculate` | R | `inventory:read` | WH | — | | MVP | Deterministic (FR-INV-11); returns inputs + `formula_version`; read-only despite POST |
| GET/PUT | `/replenishment-params/{product_id}/{warehouse_id}` | R/W | `inventory:read` / `inventory:plan` | WH | opt | ✔ (PUT) | MVP | |
| GET | `/reconciliation-runs`, `/reconciliation-runs/{id}/mismatches` | R | `inventory:reconcile` | T | — | | MVP | |
| POST | `/reconciliation-mismatches/{id}:resolve` | W | `inventory:reconcile` | WH | req | ✔ | MVP | Note only; corrections are separate adjustments |
| GET/POST | `/cycle-counts…` | R/W | `inventory:count` | WH | req | | MVP+ | |

There is deliberately **no** endpoint to create, edit or delete ledger entries or balances.

## 6. Procurement

### 6.1 Requisitions

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/requisitions` | R | `requisition:read` | S/WH | — | | MVP | `status`, `requester_id`, `mine=true`, `need_by_date_*`, `delivery_warehouse_id` |
| POST | `/requisitions` | W | `requisition:create` | WH (delivery) | opt | | MVP | Draft |
| GET | `/requisitions/{id}` | R | `requisition:read` | WH | — | | MVP | `?expand=lines,approval,history` |
| PATCH | `/requisitions/{id}` | W | `requisition:update` (own or buyer) | WH | opt | ✔ | MVP | Draft only |
| PUT | `/requisitions/{id}/lines` | W | `requisition:update` | WH | opt | ✔ | MVP | Replace lines on draft |
| POST | `/requisitions/{id}:submit` | W | `requisition:submit` | WH | req | ✔ | MVP | Validations FR-PRC-02; duplicate warning FR-PRC-03 returned as `warnings`, `?acknowledge_warnings=true` |
| POST | `/requisitions/{id}:withdraw` | W | `requisition:submit` (own) | WH | req | ✔ | MVP | pending_approval → draft |
| POST | `/requisitions/{id}:cancel` | W | `requisition:cancel` | WH | req | ✔ | MVP | Reason required |

### 6.2 RFQs, quotations and comparisons

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET/POST | `/rfqs` | R/W | `rfq:read` / `rfq:create` | WH | opt | | MVP | POST accepts `requisition_line_ids[]` or standalone lines |
| GET/PATCH | `/rfqs/{id}` | R/W | `rfq:read` / `rfq:update` | WH | opt | ✔ | MVP | Draft only for PATCH |
| PUT | `/rfqs/{id}/lines` | W | `rfq:update` | WH | opt | ✔ | MVP | Draft only |
| POST/DELETE | `/rfqs/{id}/suppliers[/{rfq_supplier_id}]` | W | `rfq:update` | WH | opt | ✔ | MVP | Eligibility check (`SUPPLIER_NOT_APPROVED`, `SUPPLIER_CATEGORY_NOT_APPROVED`) |
| POST | `/rfqs/{id}:issue` | W | `rfq:issue` | WH | req | ✔ | MVP | Sends invitations; starts RFQ workflow |
| POST | `/rfqs/{id}:extend-due-date` | W | `rfq:issue` | WH | req | ✔ | MVP | Signals workflow |
| POST | `/rfqs/{id}/suppliers/{rfq_supplier_id}:resend` | W | `rfq:issue` | WH | req | | MVP | Max 3 (`RESEND_LIMIT_REACHED`) |
| POST | `/rfqs/{id}:close` / `:withdraw` / `:cancel` | W | `rfq:issue` | WH | req | ✔ | MVP | Reason for withdraw/cancel |
| GET | `/rfqs/{id}/quotations` | R | `quotation:read` | WH | — | | MVP | Internal users only; all suppliers' quotations |
| POST | `/rfqs/{id}/quotations` | W | `quotation:capture` | WH | req | | MVP | Buyer-entered quotation on behalf of supplier (`source=manual`) |
| GET | `/quotations/{id}` | R | `quotation:read` | WH | — | | MVP | Original values + revisions |
| POST | `/rfqs/{id}/comparisons` | W | `quotation:compare` | WH | opt | | MVP | Creates immutable comparison snapshot (FR-PRC-07); body: `target_currency`, `as_of` |
| GET | `/rfqs/{id}/comparisons[/{comparison_id}]` | R | `quotation:read` | WH | — | | MVP | |
| POST | `/rfqs/{id}:award` | W | `rfq:award` | WH | req | ✔ | MVP | Body: `comparison_id`, per-line selection, `reason` required when not lowest (`SELECTION_REASON_REQUIRED`) |

### 6.3 Purchase orders and receipts

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/purchase-orders` | R | `po:read` | WH | — | | MVP | `status`, `supplier_id`, `overdue=true`, `created_at_*` |
| POST | `/purchase-orders` | W | `po:create` | WH | opt | | MVP | Manual draft |
| POST | `/rfqs/{id}/purchase-orders` | W | `po:create` | WH | req | | MVP | Drafts from awarded selection (one per supplier) |
| GET | `/purchase-orders/{id}` | R | `po:read` | WH | — | | MVP | `?expand=lines,revisions,receipts,approval` |
| PATCH / PUT lines | `/purchase-orders/{id}`, `/purchase-orders/{id}/lines` | W | `po:update` | WH | opt | ✔ | MVP | Draft only |
| POST | `/purchase-orders/{id}:submit` | W | `po:submit` | WH | req | ✔ | MVP | Supplier eligibility re-checked |
| POST | `/purchase-orders/{id}:revise` | W | `po:update` | WH | req | ✔ | MVP | From approved/sent/acknowledged/partially_received; new revision → approval again |
| POST | `/purchase-orders/{id}:send` | W | `po:send` | WH | req | ✔ | MVP | Generates PDF; publishes to portal |
| POST | `/purchase-orders/{id}:mark-acknowledged` | W | `po:update` | WH | req | ✔ | MVP | Buyer records supplier ack received outside portal |
| POST | `/purchase-orders/{id}/lines/{line_id}:short-close` | W | `po:update` | WH | req | ✔ | MVP | Reason required |
| POST | `/purchase-orders/{id}:close` / `:cancel` | W | `po:close` / `po:cancel` | WH | req | ✔ | MVP | Cancel only without receipts |
| GET | `/purchase-orders/{id}/pdf-url` | R | `po:read` | WH | — | | MVP | Signed URL ≤ 5 min |
| GET | `/receipts` | R | `receipt:read` | WH | — | | MVP | |
| POST | `/purchase-orders/{id}/receipts` | W | `receipt:create` | WH | req | | MVP | Draft receipt |
| GET/PUT | `/receipts/{id}`, `/receipts/{id}/lines` | R/W | `receipt:read` / `receipt:create` | WH | opt | ✔ | MVP | Draft only |
| POST | `/receipts/{id}:post` | W | `receipt:post` | WH | req | ✔ | MVP | Atomic inventory posting (WF-04) |
| POST | `/receipts/{id}:reverse` | W | `receipt:reverse` | WH | req | ✔ | MVP | Reason required |
| POST | `/receipts/{id}:cancel` | W | `receipt:create` | WH | req | ✔ | MVP | Draft only |

## 7. Approvals

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/approval-policies` | R | `approval_policy:read` | T | — | | MVP | |
| POST | `/approval-policies` | W | `approval_policy:manage` | T | opt | | MVP | |
| POST | `/approval-policies/{id}/versions` | W | `approval_policy:manage` | T | opt | | MVP | Draft version with rules JSON (schema-validated) |
| POST | `/approval-policies/{id}/versions/{v}:simulate` | R | `approval_policy:manage` | T | — | | MVP | Dry-run routing for a sample document; no side effects |
| POST | `/approval-policies/{id}/versions/{v}:publish` | W | `approval_policy:manage` | T | req | ✔ | MVP | Immutable after publish |
| GET | `/approvals/inbox` | R | `approval:decide` | own | — | | MVP | Steps where caller is eligible now |
| GET | `/approval-requests/{id}` | R | `approval:read` or read on the resource | resource scope | — | | MVP | Policy version, rule, steps, decisions |
| POST | `/approval-requests/{id}/steps/{step_no}:approve` | W | `approval:decide` | resource scope + eligibility | req | ✔ | MVP | `SELF_APPROVAL_FORBIDDEN`, `NOT_ELIGIBLE_APPROVER`, `APPROVAL_INVALIDATED` |
| POST | `/approval-requests/{id}/steps/{step_no}:reject` | W | `approval:decide` | as above | req | ✔ | MVP | Comment required |
| POST | `/approval-requests/{id}:reevaluate` | W | `approval_policy:manage` | T | req | ✔ | MVP | For `blocked` requests after config fix |
| POST | `/approval-delegations` | W | `approval:delegate` | own | req | | MVP+ | |

There is no endpoint to set an approval request's status directly; `approved`/`rejected`/`invalidated` result only from decisions and material-change detection.

## 8. Documents

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| POST | `/documents` | W | `document:upload` | linked resource scope or T | req | | MVP | `multipart/form-data`; `202` with `status: scanning`; duplicate hash → `duplicate_of` in response |
| GET | `/documents` | R | `document:read` | linked resource scope | — | | MVP | `status`, `doc_type`, `supplier_id`, `needs_review=true` |
| GET | `/documents/{id}` | R | `document:read` | as above | — | | MVP | Versions, extraction summary |
| GET | `/documents/{id}/versions/{v}/download-url` | R | `document:read` | as above | — | | MVP | Signed URL ≤ 5 min |
| GET | `/documents/{id}/extraction` | R | `document:review` | as above | — | | MVP | Fields with confidence, source page/bbox, matches, validation errors |
| PATCH | `/documents/{id}/extraction/fields/{field_id}` | W | `document:review` | as above | opt | ✔ | MVP | Accept/edit/reject a field; original kept |
| POST | `/documents/{id}:reprocess` | W | `document:review` | as above | req | ✔ | MVP | |
| POST | `/documents/{id}:reject` | W | `document:review` | as above | req | ✔ | MVP | |
| POST | `/documents/{id}:accept` | W | `document:review` + target create permission (`quotation:capture` or `receipt:create`) | target scope | req | ✔ | MVP | Requires all flagged fields resolved; calls owning module command; creates quotation revision or **draft** receipt |
| POST | `/documents/{id}/links` | W | `document:upload` | resource scope | opt | | MVP | Attach to a record |

## 9. AI (agents, tools, conversations)

Called by the web BFF (chat) and the AI engine (tools). See ADR-0005.

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/ai/status` | R | (authenticated) | own | — | | MVP | Whether AI is enabled for tenant/user; reasons if not |
| GET | `/ai/context` | R | (AI engine, on-behalf-of) | own | — | | MVP | Agents and tools usable by this user (intersection of agent allowlist and user permissions) |
| POST | `/ai/tools/{tool_code}:execute` | R or W per tool risk | tool's `required_permission` | per tool (e.g. WH) | req | | MVP | Body: `{agent_run_id, arguments}`; response: `{outcome: allow\|deny\|needs_approval, reason_codes[], result?, result_refs[]}`; arguments validated against tool schema; `tenant_id`/user fields forbidden |
| POST | `/ai/runs` | W | (AI engine) | own | req | | MVP | Register an agent run (returns `agent_run_id`, budgets) |
| POST | `/ai/runs/{id}:finish` | W | (AI engine) | own | req | | MVP | Status, counts |
| POST | `/ai/usage` | W | (AI engine / document worker, service) | T | req | | MVP | Model usage reports (batch) |
| POST | `/ai/runs/{id}/feedback` | W | `ai:use` | own | opt | | MVP | Thumbs + reason |
| GET | `/ai/runs` | R | `ai:audit` | T | — | | MVP | Admin view: runs, tool executions, policy decisions |
| GET/PATCH | `/admin/ai/policy` | R/W | `ai:configure` | T | opt | ✔ | MVP | Tenant AI policy; enabling a provider requires platform-side approval flag |
| GET | `/admin/ai/agents`, `/admin/ai/tools` | R | `ai:configure` | T | — | | MVP | Registry visibility (FR-AI-03/04) |
| POST | `/admin/ai/agents/{code}:enable` / `:disable` | W | `ai:configure` | T | req | | MVP | Enable fails unless pinned version `eval_status = passed` |

**AI-engine-facing chat endpoint** (served by `ai-engine`, proxied by the BFF): `POST /ai-engine/v1/chat` (SSE stream). It is not part of the business API and never accepts tenant/user identity in the body; it forwards the user's on-behalf-of token to the tool endpoint above.

**MVP tool codes** (each maps 1:1 to an existing domain read or draft command, PRD §8): `inventory.get_balances`, `inventory.get_movements`, `replenishment.calculate`, `catalog.search_products`, `warehouse.list`, `requisition.get`, `requisition.list`, `requisition.create_draft`, `rfq.get_status`, `quotation.compare` (reads latest comparison or creates one through the same command as `POST /rfqs/{id}/comparisons`), `supplier.get`, `po.create_draft_from_quotation`.

## 10. Voice (MVP+)

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| POST | `/voice/sessions` | W | `ai:use` + `voice:use` | own | req | | MVP+ | Returns short-lived speech-gateway session token; audio never passes through business API |
| POST | `/voice/sessions/{id}:end` | W | `voice:use` | own | req | | MVP+ | |
| POST | `/voice/sessions/{id}/confirmations` | W | `voice:use` | own | req | | MVP+ | User confirms read-back values (FR-VOC-02) before any draft tool runs |

## 11. Integrations

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/integrations/connector-types` | R | `integration:read` | T | — | | MVP | Capabilities |
| GET/POST | `/integrations` | R/W | `integration:read` / `integration:manage` | T | opt | | MVP | POST takes credentials once; stored in secrets manager; never returned |
| GET/PATCH | `/integrations/{id}` | R/W | `integration:read` / `integration:manage` | T | opt | ✔ | MVP | |
| PUT | `/integrations/{id}/credentials` | W | `integration:manage` | T | req | ✔ | MVP | Write-only; response contains only `updated_at` |
| POST | `/integrations/{id}:validate` / `:activate` / `:pause` / `:resume` / `:disconnect` | W | `integration:manage` | T | req | ✔ | MVP | SM-CONNECTOR |
| GET/PUT | `/integrations/{id}/mappings/{entity}` | R/W | `integration:read` / `integration:manage` | T | opt | ✔ | MVP | New mapping version on PUT |
| PUT | `/integrations/{id}/source-of-truth` | W | `integration:manage` | T | req | ✔ | MVP | |
| POST | `/integrations/{id}/sync-jobs` | W | `integration:sync` | T | req | | MVP | `{kind, entity}`; `202` |
| GET | `/integrations/{id}/sync-jobs[/{job_id}]` | R | `integration:read` | T | — | | MVP | Counts, status |
| GET | `/integrations/{id}/dead-letters` | R | `integration:read` | T | — | | MVP | Redacted error detail |
| POST | `/integrations/{id}/dead-letters:replay` | W | `integration:sync` | T | req | | MVP | Selected ids |
| GET | `/integrations/{id}/conflicts` | R | `integration:read` | T | — | | MVP | |
| POST | `/integrations/{id}/conflicts/{cid}:resolve` | W | `integration:manage` | T | req | ✔ | MVP | `keep_ours` / `accept_theirs` (through domain command) |
| GET | `/integrations/{id}/reconciliation-report` | R | `integration:read` | T | — | | MVP | |
| POST | `/webhooks/v1/{integration_id}` | W | (signature) | integration's tenant | (replay store) | | MVP | See standards §9 |

## 12. Notifications and dashboard

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| GET | `/notifications` | R | (authenticated) | own | — | | MVP | `status=unread` |
| POST | `/notifications/{id}:mark-read`, `/notifications:mark-all-read` | W | (authenticated) | own | opt | | MVP | |
| GET/PUT | `/me/notification-preferences` | R/W | (authenticated) | own | opt | | MVP+ | |
| GET | `/dashboard/kpis` | R | `dashboard:read` | user's scope | — | | MVP | `?warehouse_id=&from=&to=`; each KPI includes `definition_code`, `value`, `unit`/`currency`, `as_of`, `freshness_seconds`, `limitations` |
| GET | `/dashboard/kpi-definitions` | R | `dashboard:read` | T | — | | MVP | Formula, sources, windows (FR-ANL-02) |

## 13. Supplier portal API (`/portal/v1`)

Separate, narrower schemas; every query is filtered by the caller's `supplier_id` in addition to tenant. Internal-only fields (other suppliers, internal notes, comparison results, internal prices) do not exist in these schemas.

| Method | Path | A | Permission | Scope | Idem | IfM | Rel | Notes |
|---|---|---|---|---|---|---|---|---|
| POST | `/portal/v1/invitations/{token}:accept` | W | (invitation token) | — | req | | MVP | Unauthenticated except token; rate-limited; links new OIDC identity |
| GET | `/portal/v1/me` | R | `portal:access` | sup | — | | MVP | |
| GET/PATCH | `/portal/v1/supplier` | R/W | `portal:access` / `portal:profile_update` | sup | opt | ✔ | MVP | Permitted fields only (contacts, addresses) |
| GET | `/portal/v1/rfqs` | R | `portal:access` | sup | — | | MVP | Only RFQs where this supplier is invited; marks invitation `viewed` on detail read |
| GET | `/portal/v1/rfqs/{id}` | R | `portal:access` | sup | — | | MVP | Lines, due date, terms; no other suppliers |
| POST | `/portal/v1/rfqs/{id}:decline` | W | `portal:quote` | sup | req | | MVP | Reason |
| GET | `/portal/v1/rfqs/{id}/quotation` | R | `portal:access` | sup | — | | MVP | Own current quotation + revisions |
| PUT | `/portal/v1/rfqs/{id}/quotation/draft` | W | `portal:quote` | sup | opt | ✔ | MVP | Save draft |
| POST | `/portal/v1/rfqs/{id}/quotation:submit` | W | `portal:quote` | sup | req | ✔ | MVP | Before due (`RFQ_CLOSED`); creates new revision if one exists |
| POST | `/portal/v1/rfqs/{id}/quotation:withdraw` | W | `portal:quote` | sup | req | ✔ | MVP | Before due |
| POST | `/portal/v1/documents` | W | `portal:quote` | sup | req | | MVP | Attachments for own quotation only |
| GET | `/portal/v1/purchase-orders[/{id}]` | R | `portal:access` | sup | — | | MVP | POs sent to this supplier; PDF URL |
| POST | `/portal/v1/purchase-orders/{id}:acknowledge` | W | `portal:po_ack` | sup | req | ✔ | MVP+ | Accept or propose delivery date changes |
| POST | `/portal/v1/purchase-orders/{id}/delivery-updates` | W | `portal:po_ack` | sup | req | | MVP+ | |

## 14. Internal service endpoints (`/internal/v1`, not publicly routed)

| Method | Path | Caller | Notes |
|---|---|---|---|
| POST | `/internal/v1/documents/{id}/extraction-results` | document-worker | Store extraction output; moves document to `needs_review`. Signed context envelope required |
| POST | `/internal/v1/documents/{id}:scan-result` | document-worker | Clean/infected |
| GET | `/internal/v1/health`, `/internal/v1/ready` | platform | Liveness/readiness (also exposed as `/healthz`, `/readyz` without data) |

Workers in the `scai` codebase (workflow-worker, outbox-relay) call domain services in-process and do not use HTTP.

## 15. Permission codes introduced by this catalogue

`tenant:read`, `tenant:configure`, `org:read`, `org:manage`, `user:read`, `user:invite`, `user:manage`, `role:read`, `role:assign`, `team:read`, `team:manage`, `audit:read`, `fx:read`, `fx:manage`, `catalog:read`, `catalog:manage`, `product:create`, `product:update`, `supplier:read`, `supplier:create`, `supplier:update`, `supplier:manage_status`, `supplier:invite_portal`, `contract:read`, `contract:manage`, `warehouse:read`, `warehouse:manage`, `location:manage`, `inventory:read`, `inventory:receive`, `inventory:issue`, `inventory:change_state`, `inventory:reverse`, `inventory:adjust`, `inventory:transfer`, `inventory:reserve`, `inventory:plan`, `inventory:reconcile`, `inventory:count`, `requisition:read`, `requisition:create`, `requisition:update`, `requisition:submit`, `requisition:cancel`, `rfq:read`, `rfq:create`, `rfq:update`, `rfq:issue`, `rfq:award`, `quotation:read`, `quotation:capture`, `quotation:compare`, `po:read`, `po:create`, `po:update`, `po:submit`, `po:send`, `po:close`, `po:cancel`, `receipt:read`, `receipt:create`, `receipt:post`, `receipt:reverse`, `approval_policy:read`, `approval_policy:manage`, `approval:read`, `approval:decide`, `approval:delegate`, `document:upload`, `document:read`, `document:review`, `ai:use`, `ai:audit`, `ai:configure`, `voice:use`, `integration:read`, `integration:manage`, `integration:sync`, `dashboard:read`, `portal:access`, `portal:profile_update`, `portal:quote`, `portal:po_ack`.

The role → permission mapping is seeded in Prompt 9 from the PRD §4.3 matrix. Note: `approval:decide` alone does not make someone an approver; eligibility also comes from the policy step (FR-APR).
