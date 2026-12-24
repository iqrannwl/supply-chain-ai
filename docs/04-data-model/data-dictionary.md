# SupplyChain AI — Data dictionary (Prompt 4)

Status: **DRAFT — awaiting review**. Read [erd.md](erd.md) §1 first: standard columns, types, tenant isolation and deletion rules apply everywhere and are not repeated.

**How to read each table**
- Header line: **Owner** module · **Sens.** sensitivity (I/C/P; S never stored) · **Kind** (`mutable` = standard columns incl. `version`; `append-only` = `id, tenant_id, created_at, created_by(_type)` only, no update/delete) · **Delete** policy.
- Columns: listed columns are in addition to the standard ones. All columns are `NOT NULL` unless marked **NULL**.
- `→ t` = composite FK `(tenant_id, col) → t(tenant_id, id)` for tenant-owned targets; plain FK for global targets.
- `UQ` unique, `IX` index, `CK` check. Every tenant-owned table also has `UQ (tenant_id, id)`, RLS, and leading-`tenant_id` indexes on its FKs (not repeated).
- Status transitions refer to SRS §9 state machines (SM-*).

---

## A. Tenancy and identity

### tenant (global)
Platform-level customer account. **Owner** tenancy · **Sens.** I · **Kind** mutable (no `tenant_id`) · **Delete** tenant-exit procedure only.
| Column | Type | Notes |
|---|---|---|
| name | text | |
| slug | text | UQ; `CK ~ '^[a-z0-9-]{3,40}$'` |
| status | text | `CK IN ('provisioning','active','suspended','exiting','deleted')` |
| default_currency | char(3) | |
| default_timezone | text | IANA |
| data_region | text | e.g. `eu-west-1`; informs storage placement |

### tenant_settings
One row per tenant; operational switches. **Owner** tenancy · **Sens.** I · mutable · cascade with tenant.
| Column | Type | Notes |
|---|---|---|
| allow_negative_available | boolean | default false (FR-TEN-07) |
| require_mfa | boolean | default false; tokens without an MFA `amr` value are refused (Prompt 9) |
| audit_retention_days | integer | default 2555 (7 years); `CK 365..36500` (Prompt 10) |
| adjustment_approval_limit_amount | numeric(20,4) | **NULL** = always use qty limit |
| adjustment_approval_limit_currency | char(3) | **NULL** |
| adjustment_approval_limit_qty | numeric(20,6) | **NULL** |
| over_receipt_tolerance_pct | numeric(7,4) | default 0; `CK 0..100` |
| doc_confidence_threshold | numeric(5,4) | default 0.85 |
| ai_conversation_retention_days | integer | default 90; `CK 1..3650` |
| document_retention_days | integer | default 2555 |
| replenishment_defaults | jsonb | `{demand_window_days, horizon_days, safety_stock_days}` |
| number_formats | jsonb | per document type prefix/pattern (C-12) |
UQ (tenant_id).

### organization
The customer organisation; maps to IdP organization. **Owner** tenancy · I · mutable · archive.
| Column | Type | Notes |
|---|---|---|
| name | text | |
| idp_issuer | text | |
| idp_org_id | text | UQ (idp_issuer, idp_org_id) — global uniqueness so login maps to exactly one tenant |
UQ (tenant_id) while C-01 = one org per tenant.

### legal_entity
**Owner** tenancy · I (registration ids C) · mutable · archive.
| Column | Type | Notes |
|---|---|---|
| code | text | UQ (tenant_id, lower(code)) |
| name | text | |
| base_currency | char(3) | |
| registration_fields | jsonb | tenant-configured identifiers (no hard-coded country rules) |
| status | text | `active` \| `archived` |

### site
**Owner** tenancy · I · mutable · archive.
| Column | Type | Notes |
|---|---|---|
| legal_entity_id | uuid → legal_entity | |
| code | text | UQ (tenant_id, lower(code)) |
| name | text | |
| timezone | text | IANA |
| address | jsonb | structured address |
| status | text | `active` \| `archived` |

### app_user (global)
A person identity from the IdP. **Owner** identity · **Sens.** P · mutable (no tenant_id, no RLS; accessed only via identity service) · anonymise on request when no active membership.
| Column | Type | Notes |
|---|---|---|
| idp_issuer | text | |
| idp_subject | text | UQ (idp_issuer, idp_subject) |
| email | text | IX lower(email) |
| display_name | text | |
| status | text | `active` \| `disabled` |
| last_login_at | timestamptz | **NULL** |

Login is resolved by the SECURITY DEFINER function `app_resolve_login(issuer, subject, org_id)` (M03), the only path from a token to a tenant before tenant context exists. The runtime role may update only `email`, `display_name`, `last_login_at`, `updated_at`.

### membership
User ↔ tenant. **Owner** identity · P · mutable · deactivate, never delete (audit references).
| Column | Type | Notes |
|---|---|---|
| user_id | uuid → app_user | UQ (tenant_id, user_id) |
| kind | text | `internal` \| `supplier` |
| status | text | `invited` \| `active` \| `deactivated` |
| deactivated_at | timestamptz | **NULL** |
| sessions_revoked_at | timestamptz | **NULL**; tokens issued before this are rejected (FR-TEN-04) |

### invitation
**Owner** identity · P · mutable · purge 90 days after terminal state.
| Column | Type | Notes |
|---|---|---|
| email | text | |
| kind | text | `internal` \| `supplier` |
| supplier_id | uuid → supplier **NULL** | required when kind = supplier (`CK`); FK constraint added in M08 |
| proposed_roles | jsonb | `[{role_code, scope_type, scope_id}]` |
| token_hash | text | UQ; SHA-256 of single-use token (token never stored) |
| expires_at | timestamptz | |
| status | text | `pending` \| `accepted` \| `expired` \| `revoked` \| `failed` |
| accepted_membership_id | uuid → membership **NULL** | |

### role (global for system roles)
**Owner** authz · I · mutable (system roles seeded by migration).
| Column | Type | Notes |
|---|---|---|
| tenant_id | uuid **NULL** | NULL = system role; set = custom role (FUT) |
| code | text | UQ (coalesce(tenant_id, zero-uuid), code); e.g. `buyer` |
| name | text | |
| audience | text | `internal` \| `supplier` |

### permission (global)
| Column | Type | Notes |
|---|---|---|
| code | text | UQ; `resource:action`, e.g. `requisition:submit` |
| description | text | |
| risk | text | `read` \| `write` \| `admin` |

### role_permission
`role_id` → role, `permission_id` → permission; PK (role_id, permission_id). Seeded.

### role_assignment
A user's role within a scope (ABAC). **Owner** authz · I · mutable · delete allowed (audited).
| Column | Type | Notes |
|---|---|---|
| membership_id | uuid → membership | |
| role_id | uuid → role | |
| scope_type | text | `tenant` \| `legal_entity` \| `site` \| `warehouse` |
| scope_id | uuid **NULL** | NULL iff scope_type = tenant (`CK`); polymorphic, validated by service |
UQ (tenant_id, membership_id, role_id, scope_type, coalesce(scope_id, zero-uuid)).

### team, team_member
Approver groups. `team`: code UQ, name, status. `team_member`: team_id → team, membership_id → membership, UQ (tenant_id, team_id, membership_id).

---

## B. Platform support

### number_sequence
Per-tenant document numbering. **Owner** shared · I · mutable.
| Column | Type | Notes |
|---|---|---|
| doc_type | text | `requisition` \| `rfq` \| `po` \| `receipt` \| `adjustment` \| `transfer` |
| period | text | e.g. `2027` (yearly reset, C-12) |
| next_value | bigint | incremented with `UPDATE … RETURNING` in the command transaction |
UQ (tenant_id, doc_type, period).

### idempotency_key
> Built in M07 (Prompt 11), `scai.platform.idempotency`. Also has `id`, `tenant_id`, `created_at`; RLS by tenant.
**Owner** shared · C (stores responses) · mutable · purge after `expires_at`.
| Column | Type | Notes |
|---|---|---|
| key | text | UQ (tenant_id, principal_id, key) |
| principal_id | uuid | |
| request_hash | text | SHA-256 of method+path+body; mismatch → `IDEMPOTENCY_KEY_REUSED` |
| status | text | `in_progress` \| `completed` |
| response_status | integer **NULL** | |
| response_body | jsonb **NULL** | |
| expires_at | timestamptz | created + 24 h |

### outbox_event
> Built in M07 (Prompt 11), `scai.platform.outbox`. Also has `id`, `tenant_id`, `occurred_at`; RLS by tenant; `scai_app` may only INSERT. The relay (the only writer of `published_at`) arrives with the first consumer.
**Owner** shared · C · append-only (relay sets `published_at` through a narrow function — the only allowed update) · purge 30 days after publish.
| Column | Type | Notes |
|---|---|---|
| event_type | text | e.g. `po.approved` |
| schema_version | integer | |
| aggregate_type | text | |
| aggregate_id | uuid | |
| aggregate_version | integer | for consumer ordering |
| correlation_id | text | |
| causation_id | text **NULL** | |
| payload | jsonb | no secrets; IDs + minimal fields |
| published_at | timestamptz **NULL** | IX (published_at) WHERE published_at IS NULL |

### inbox_event
Consumer dedupe. PK (consumer, event_id); `tenant_id`, `processed_at`. Purge after 30 days.

### audit_event
**Owner** audit · C/P (change summary may include names) · append-only · retention 7 years (configurable ≥ 1).
| Column | Type | Notes |
|---|---|---|
| occurred_at | timestamptz | |
| actor_type | text | `user` \| `supplier_user` \| `system` \| `ai_agent` \| `integration` |
| actor_id | uuid **NULL** | user / agent_version / integration id |
| on_behalf_of_user_id | uuid **NULL** | for AI actions |
| action | text | from the action catalogue (`scai.audit.catalog`), e.g. `po.sent`, `auth.login_rejected` |
| resource_type | text | |
| resource_id | uuid **NULL** | |
| outcome | text | `success` \| `denied` \| `failed` |
| reason_code | text **NULL** | |
| correlation_id | text | |
| source | text | `web` \| `api` \| `portal` \| `worker` \| `integration` \| `ai` \| `cli` (operator commands) |
| ip_hash | text **NULL** | salted hash |
| change_summary | jsonb **NULL** | field names; old/new only for non-sensitive fields |
IX (tenant_id, occurred_at DESC), (tenant_id, resource_type, resource_id), (tenant_id, actor_id, occurred_at), (tenant_id, id DESC) for paging. Partition by month later (M20). Deletion only through `app_purge_expired_audit` for rows past `tenant_settings.audit_retention_days` (M04b); see [audit.md](../engineering/audit.md).

### platform_audit_event (global)
Same columns as `audit_event` plus `tenant_id` **NULL**; for operator actions (tenant provisioning, retention purge) and security events with no tenant (rejected sign-in from an unknown organization). Runtime role: INSERT only. Readable only by platform security. Created in M04b (Prompt 10).

### fx_rate
**Owner** shared (finance config) · I · mutable · keep history.
| Column | Type | Notes |
|---|---|---|
| from_currency | char(3) | |
| to_currency | char(3) | `CK from <> to` |
| rate | numeric(20,10) | `CK > 0` |
| valid_on | date | |
| source | text | e.g. `manual`, provider name |
UQ (tenant_id, from_currency, to_currency, valid_on). Lookup = latest `valid_on <= date`.

---

## C. Catalog

> Built in migration M07 (Prompt 11); rules and enforcement: [catalog.md](../engineering/catalog.md). `product.embedding` is deferred to Prompt 21. `uom.status` and `category.status` are `active | archived`.

### uom
| Column | Type | Notes |
|---|---|---|
| code | text | UQ (tenant_id, lower(code)); e.g. `EA`, `CS`, `KG` |
| name | text | |
| decimal_places | smallint | `CK 0..6`; quantities entered in this UOM must respect it |
| status | text | `active` \| `archived` |
**Owner** catalog · I · mutable · archive.

### category
| Column | Type | Notes |
|---|---|---|
| parent_id | uuid → category **NULL** | |
| code | text | UQ (tenant_id, lower(code)) |
| name | text | |
| path | text | materialised path of ids for subtree queries; IX text_pattern_ops |
| depth | smallint | `CK 0..5` (max depth 6) |
| attribute_schema | jsonb | `[{key, label, type: text|number|boolean|enum, required, options}]`; inherited by children |
| status | text | `active` \| `archived` |
**Owner** catalog · I · mutable · archive. No cycles (service).

### product
Stockable SKU (C-02). **Owner** catalog · I (standard_cost C) · mutable · archive.
| Column | Type | Notes |
|---|---|---|
| sku | text | UQ (tenant_id, lower(sku)); `CK` code format (C-08) |
| name | text | IX gin (name gin_trgm_ops) for search |
| description | text **NULL** | |
| category_id | uuid → category | |
| base_uom_id | uuid → uom | immutable after first transaction |
| status | text | `active` \| `inactive` \| `archived` |
| attributes | jsonb | validated against category schema; IX gin |
| standard_cost | numeric(20,6) **NULL** | C-03 |
| standard_cost_currency | char(3) **NULL** | `CK` both null or both set |
| embedding | vector(1536) **NULL** | semantic search for AI matching; dimension set by chosen embedding model **[CONFIRM in Prompt 21]** |
| external_ref | text **NULL** | convenience copy of primary ERP id (authoritative in `external_id_map`) |

### product_uom
Units a product can be handled in, including the base unit (factor 1). **Owner** catalog · I · mutable until locked.
| Column | Type | Notes |
|---|---|---|
| product_id | uuid → product | |
| uom_id | uuid → uom | UQ (tenant_id, product_id, uom_id) |
| factor_to_base | numeric(20,10) | `CK > 0`; base row = 1 |
| is_base | boolean | partial UQ (tenant_id, product_id) WHERE is_base |
| purpose | text[] | subset of `{stock, purchase, sales}` |
| locked_at | timestamptz **NULL** | set on first use; factor update rejected when set (INV-5) |

### product_barcode
`product_id` → product, `barcode text` UQ (tenant_id, barcode), `barcode_type text` (`ean13`, `upc`, `gtin14`, `code128`, `internal`), `product_uom_id` → product_uom **NULL** (barcode for a case vs each).

---

## D. Suppliers

> Built in migration M08 (Prompt 12); rules: [suppliers.md](../engineering/suppliers.md). As built: `supplier` also has `country`, `identifier_index text[]` (normalised values for duplicate detection), `duplicate_override_reason`, `submitted_by/at`, `decided_by/at`; `scorecard jsonb` became the table `supplier_scorecard` (per period: on-time %, quantity accuracy %, quote response %, lead-time variance, counts, `computed_at`); `supplier_address` has typed columns (`line1`, `line2`, `city`, `region`, `postal_code`, `country`) instead of `address jsonb`; `supplier_user_link` is replaced by `membership.supplier_id` (FK, `CHECK (kind = 'supplier' OR supplier_id IS NULL)`). Identifier field definitions live in `tenant_settings.supplier_identifier_fields`. `current_approval_request_id` arrives with the approval engine (Prompt 20).

### supplier
**Owner** suppliers · C (terms), P (none directly) · mutable · archive. Status per SM-SUPPLIER.
| Column | Type | Notes |
|---|---|---|
| code | text | UQ (tenant_id, lower(code)) |
| legal_name | text | IX trigram for duplicate detection |
| trading_name | text **NULL** | |
| tax_identifiers | jsonb | tenant-configured fields; IX on normalised primary tax id for duplicate warning |
| default_currency | char(3) | |
| payment_terms_text | text **NULL** | |
| payment_terms_net_days | integer **NULL** | `CK >= 0` |
| incoterms | text **NULL** | |
| status | text | `draft` \| `pending_approval` \| `approved` \| `rejected` \| `suspended` \| `archived` |
| status_reason | text **NULL** | required for suspended/rejected (`CK`) |
| current_approval_request_id | uuid → approval_request **NULL** | |
| scorecard | jsonb **NULL** | computed metrics + `computed_at` (FR-SUP-05) |
| notes | text **NULL** | |

### supplier_contact
`supplier_id` → supplier, `name`, `email` **NULL**, `phone` **NULL**, `role_title` **NULL**, `is_primary boolean` (partial UQ per supplier), `status`. **Sens.** P. Delete allowed if no portal link (audited).

### supplier_address
`supplier_id`, `type` (`remit`, `order`, `ship_from`), `address jsonb`, `is_default`. **Sens.** I.

### supplier_category
Approved categories. PK-like UQ (tenant_id, supplier_id, category_id).

### supplier_product
Cross-reference. **Owner** suppliers · C · mutable.
| Column | Type | Notes |
|---|---|---|
| supplier_id | uuid → supplier | |
| product_id | uuid → product | |
| supplier_sku | text | UQ (tenant_id, supplier_id, lower(supplier_sku)) |
| purchase_uom_id | uuid → uom | must exist in product_uom (service) |
| pack_size | numeric(20,6) | `CK > 0`, in purchase UOM |
| moq | numeric(20,6) **NULL** | in purchase UOM |
| lead_time_days | integer **NULL** | `CK >= 0` |
| last_quoted_unit_price | numeric(20,6) **NULL** | read-only, set from accepted quotation |
| last_quoted_currency | char(3) **NULL** | |
| last_quoted_at | timestamptz **NULL** | |
| is_preferred | boolean | partial UQ (tenant_id, product_id) WHERE is_preferred |
| status | text | `active` \| `inactive` |

### supplier_user_link (not built — replaced by `membership.supplier_id`, Prompt 12 review)
Portal identity ↔ supplier. `membership_id` → membership (kind = supplier), `supplier_id` → supplier, `status` (`active`, `deactivated`). UQ (tenant_id, membership_id) — one supplier per portal membership (Q-13 allows many users per supplier).

### supplier_contract (MVP+)
`supplier_id`, `contract_number` UQ per tenant, `valid_from date`, `valid_to date` (`CK >= valid_from`), `currency`, `terms_text`, `status` (`draft`, `active`, `expired`, `terminated`), `document_id` → document **NULL**. **Sens.** C.

### supplier_contract_price (MVP+)
`contract_id`, `product_id`, `uom_id`, `unit_price numeric(20,6)`, `min_qty numeric(20,6)` default 0. UQ (tenant_id, contract_id, product_id, uom_id, min_qty).

---

## E. Warehouses

Built in Prompt 13 (migration `0008_m09_warehouses.py`); rules in
[warehouses.md](../engineering/warehouses.md).

### warehouse
**Owner** warehouses · I · mutable · archive.
| Column | Type | Notes |
|---|---|---|
| site_id | uuid → site | legal entity derived via site (C-04 ownership) |
| code | text | `^[A-Za-z0-9._]{1,32}$`; UQ (tenant_id, lower(code)); never changes (starts every location path) |
| name | text | |
| timezone | text | IANA name; defaults from site |
| status | text | `active` \| `inactive` \| `archived` |
| default_receiving_location_id | uuid → location **NULL** | DEFERRABLE composite FK (tenant_id, id, column) → location (tenant_id, warehouse_id, id), so it stays in this warehouse; set on creation (FR-WH-04) |
| default_quarantine_location_id | uuid → location **NULL** | same |
| transit_location_id | uuid → location **NULL** | same; system location for inbound in-transit stock |

### location
Zone/aisle/rack/bin and system locations. **Owner** warehouses · I · mutable · deactivate only when balance = 0 and never delete once referenced (FR-WH-03).
| Column | Type | Notes |
|---|---|---|
| warehouse_id | uuid → warehouse | |
| parent_id | uuid → location **NULL** | composite FK (tenant_id, warehouse_id, parent_id) keeps it in the same warehouse; parent ranks above child (service) |
| level | text | `zone` \| `aisle` \| `rack` \| `bin` |
| code | text | `^[A-Za-z0-9._]{1,32}$` (no `-`); UQ among siblings (tenant_id, warehouse_id, parent_id, lower(code)) `NULLS NOT DISTINCT` — decided at the Prompt 13 review |
| full_path_code | text | derived, e.g. `WH1-A-03-R2-B05`; UQ (tenant_id, warehouse_id, lower(full_path_code)); trigram index for search |
| name | text **NULL** | |
| system_type | text **NULL** | `receiving` \| `quarantine` \| `transit`; partial UQ (tenant_id, warehouse_id, system_type); `CHECK` system locations are top-level stockable bins |
| is_stockable | boolean | stock may only be posted to stockable locations; defaults to true for bins |
| is_active | boolean | |
| attributes | jsonb | up to 30 key/value pairs (text, integer or bool); typed capacity fields MVP+ |
| referenced_at | timestamptz **NULL** | set by inventory on first use (Prompt 14); from then on code and place are fixed |

---

## F. Inventory

### stock_movement
One business stock command. **Owner** inventory · C · append-only (status column only moves `posted → reversed`).
| Column | Type | Notes |
|---|---|---|
| movement_number | text | from number_sequence (`MOV-…`); UQ |
| movement_type | text | `receive` \| `issue` \| `adjust` \| `change_state` \| `transfer_out` \| `transfer_in` \| `reserve` \| `release` \| `reverse` \| `opening_balance` |
| warehouse_id | uuid → warehouse | primary warehouse of the command |
| source_type | text **NULL** | `receipt` \| `transfer` \| `adjustment` \| `reservation` \| `integration` \| `manual` |
| source_id | uuid **NULL** | polymorphic; validated by service |
| reason_code | text **NULL** | required for issue/adjust/change_state (`CK`) |
| reason_text | text **NULL** | |
| reverses_movement_id | uuid → stock_movement **NULL** | required iff movement_type = reverse (`CK`); UQ (a movement can be reversed once) |
| idempotency_key | text | UQ (tenant_id, idempotency_key) |
| correlation_id | text | |
| status | text | `posted` \| `reversed` |
| posted_at | timestamptz | business time (UTC) |

### stock_ledger
Immutable entry per (product, location, state) delta. **Owner** inventory · C · **append-only, no UPDATE/DELETE grant, guard trigger** · never deleted while tenant active.
| Column | Type | Notes |
|---|---|---|
| movement_id | uuid → stock_movement | |
| product_id | uuid → product | |
| location_id | uuid → location | |
| warehouse_id | uuid → warehouse | denormalised for queries; must match location (service) |
| stock_state | text | `available` \| `reserved` \| `damaged` \| `quarantined` \| `in_transit` |
| qty_base | numeric(20,6) | signed; `CK <> 0` |
| qty_entered | numeric(20,6) | signed, in entered UOM |
| entered_uom_id | uuid → uom | |
| factor_to_base | numeric(20,10) | snapshot (INV-5) |
| reverses_ledger_id | uuid → stock_ledger **NULL** | |
| posted_at | timestamptz | |
IX (tenant_id, product_id, location_id, stock_state, posted_at), (tenant_id, movement_id), (tenant_id, warehouse_id, posted_at).

### stock_balance
Projection. **Owner** inventory · C · mutable (only by inventory posting; no API).
| Column | Type | Notes |
|---|---|---|
| product_id | uuid → product | |
| location_id | uuid → location | |
| warehouse_id | uuid → warehouse | denormalised |
| stock_state | text | as ledger |
| quantity_base | numeric(20,6) | `CK (stock_state = 'available' OR quantity_base >= 0)` (INV-3) |
| last_movement_id | uuid → stock_movement | |
| last_posted_at | timestamptz | freshness shown in UI/AI |
UQ (tenant_id, product_id, location_id, stock_state). IX (tenant_id, warehouse_id, product_id). Uses standard `version`.

### stock_reservation
| Column | Type | Notes |
|---|---|---|
| product_id, location_id, warehouse_id | uuid | |
| quantity_base | numeric(20,6) | `CK > 0` |
| quantity_remaining_base | numeric(20,6) | `CK 0 <= x <= quantity_base` |
| reference_type | text | `manual` \| `transfer` \| `external` (C-10) |
| reference_id | uuid **NULL** | |
| reference_text | text **NULL** | |
| expires_at | timestamptz **NULL** | expiry job releases |
| status | text | `active` \| `partially_released` \| `released` \| `consumed` \| `expired` |
| reserve_movement_id | uuid → stock_movement | |
**Owner** inventory · C · mutable.

### stock_transfer
| Column | Type | Notes |
|---|---|---|
| transfer_number | text | UQ |
| from_warehouse_id | uuid → warehouse | |
| to_warehouse_id | uuid → warehouse | `CK <> from`; same legal entity (C-04, service) |
| status | text | `draft` \| `in_transit` \| `partially_received` \| `received` \| `cancelled` \| `discrepancy` |
| lines | — | see `stock_transfer_line` |
| out_movement_id | uuid → stock_movement **NULL** | |
`stock_transfer_line`: transfer_id, product_id, from_location_id, qty_entered, uom_id, qty_base, qty_received_base (`CK <= qty_base`). In-movements link via `stock_movement.source_id`.

### stock_adjustment
| Column | Type | Notes |
|---|---|---|
| adjustment_number | text | UQ |
| warehouse_id, location_id, product_id | uuid | |
| stock_state | text | |
| qty_entered | numeric(20,6) | signed, `CK <> 0` |
| uom_id | uuid → uom | |
| qty_base | numeric(20,6) | |
| reason_code | text | tenant list |
| reason_text | text **NULL** | |
| value_amount | numeric(20,4) **NULL** | |qty_base| × standard cost |
| value_currency | char(3) **NULL** | |
| status | text | `draft` \| `pending_approval` \| `posted` \| `rejected` \| `cancelled` (SM-STOCK_ADJUSTMENT) |
| current_approval_request_id | uuid → approval_request **NULL** | |
| movement_id | uuid → stock_movement **NULL** | `CK status <> 'posted' OR movement_id IS NOT NULL` |

### replenishment_param
Product × warehouse overrides of tenant defaults (FR-INV-11). `product_id`, `warehouse_id` (UQ with tenant), `demand_window_days`, `horizon_days`, `lead_time_days`, `safety_stock_qty_base` **NULL**, `safety_stock_days` **NULL** (`CK` one of them set), `moq_base` **NULL**, `pack_size_base` **NULL**, `is_active`. All integer/numeric(20,6) with `CK >= 0`.

### reconciliation_run / reconciliation_mismatch
`reconciliation_run`: `kind` (`ledger_vs_balance`, `reservations`, `po_received`, `erp_balances`), `started_at`, `finished_at` **NULL**, `status` (`running`, `succeeded`, `failed`), `checked_count`, `mismatch_count`. `reconciliation_mismatch`: `run_id`, `key jsonb` (product/location/state), `expected numeric(20,6)`, `actual numeric(20,6)`, `status` (`open`, `investigating`, `resolved`), `resolution_note` **NULL**, `resolved_by` **NULL**. Never auto-corrects.

---

## G. Procurement

### requisition
**Owner** procurement · C · mutable · cancel (C-05). SM-REQUISITION.
| Column | Type | Notes |
|---|---|---|
| requisition_number | text | UQ |
| requester_id | uuid → app_user | |
| legal_entity_id | uuid → legal_entity | |
| site_id | uuid → site | |
| delivery_warehouse_id | uuid → warehouse | must belong to site (service) |
| need_by_date | date | warehouse timezone |
| reason | text | |
| budget_reference | text **NULL** | |
| status | text | `draft` \| `pending_approval` \| `approved` \| `rejected` \| `partially_converted` \| `converted` \| `cancelled` |
| estimated_total_amount | numeric(20,4) **NULL** | |
| estimated_total_currency | char(3) **NULL** | |
| current_approval_request_id | uuid → approval_request **NULL** | |
| source | text | `manual` \| `ai_draft` \| `replenishment` \| `integration` |
| source_agent_run_id | uuid → agent_run **NULL** | set when created by AI tool |
| submitted_at, approved_at, cancelled_at | timestamptz **NULL** | |
| cancel_reason | text **NULL** | |
IX (tenant_id, status, need_by_date), (tenant_id, requester_id, created_at).

### requisition_line
| Column | Type | Notes |
|---|---|---|
| requisition_id | uuid → requisition | |
| line_no | integer | UQ (tenant_id, requisition_id, line_no) |
| product_id | uuid → product **NULL** | NULL iff `is_non_catalog` (`CK`) (C-06) |
| is_non_catalog | boolean | |
| description | text | copy of product name or free text |
| quantity | numeric(20,6) | `CK > 0` |
| uom_id | uuid → uom | |
| quantity_base | numeric(20,6) **NULL** | NULL for non-catalog |
| suggested_supplier_id | uuid → supplier **NULL** | |
| estimated_unit_price | numeric(20,6) **NULL** | |
| estimated_currency | char(3) **NULL** | |
| need_by_date | date **NULL** | overrides header |
| status | text | `open` \| `on_rfq` \| `on_po` \| `cancelled` |
| notes | text **NULL** | |

### rfq
SM-RFQ. **Owner** procurement · C · mutable.
| Column | Type | Notes |
|---|---|---|
| rfq_number | text | UQ |
| buyer_id | uuid → app_user | |
| legal_entity_id | uuid → legal_entity | |
| delivery_warehouse_id | uuid → warehouse | |
| response_due_at | timestamptz | `CK > created_at` at issue (service) |
| terms_text | text **NULL** | |
| selection_mode | text | `manual` (MVP only value; FR-PRC-08) |
| status | text | `draft` \| `issued` \| `closed` \| `awarded` \| `withdrawn` \| `cancelled` |
| issued_at, closed_at, awarded_at | timestamptz **NULL** | |
| workflow_run_id | uuid → workflow_run **NULL** | |
| status_reason | text **NULL** | |

### rfq_line
`rfq_id`, `line_no` (UQ per rfq), `product_id` **NULL** / `is_non_catalog` (`CK`), `description`, `quantity`, `uom_id`, `quantity_base` **NULL**, `need_by_date`, `requisition_line_id` → requisition_line **NULL**. A requisition line may be sourced by at most one active RFQ line (partial UQ on requisition_line_id WHERE status active).

### rfq_supplier
Invitation. **Sens.** C.
| Column | Type | Notes |
|---|---|---|
| rfq_id | uuid → rfq | |
| supplier_id | uuid → supplier | UQ (tenant_id, rfq_id, supplier_id) |
| status | text | `invited` \| `viewed` \| `responded` \| `declined` \| `expired` \| `withdrawn` |
| invited_at | timestamptz | |
| invitation_expires_at | timestamptz | |
| resend_count | smallint | `CK 0..3` |
| last_sent_at | timestamptz **NULL** | |
| decline_reason | text **NULL** | |

### quotation
SM-QUOTATION; immutable after submit (PRC-2). **Sens.** C (supplier-isolated).
| Column | Type | Notes |
|---|---|---|
| rfq_supplier_id | uuid → rfq_supplier | |
| rfq_id | uuid → rfq | denormalised |
| supplier_id | uuid → supplier | denormalised for portal filter |
| revision_no | integer | UQ (tenant_id, rfq_supplier_id, revision_no) |
| status | text | `draft` \| `submitted` \| `superseded` \| `withdrawn` \| `under_review` \| `selected` \| `not_selected` |
| currency | char(3) | as submitted |
| valid_until | date **NULL** | NULL → flagged `missing:validity` |
| freight_amount | numeric(20,4) **NULL** | |
| tax_treatment_text | text **NULL** | |
| payment_terms_text | text **NULL** | |
| notes | text **NULL** | |
| source | text | `portal` \| `manual` \| `document` |
| source_document_version_id | uuid → document_version **NULL** | required when source = document |
| submitted_at | timestamptz **NULL** | |
| submitted_by_type | text **NULL** | |
Partial UQ (tenant_id, rfq_supplier_id) WHERE status NOT IN ('superseded','withdrawn') (PRC-1).

### quotation_line
| Column | Type | Notes |
|---|---|---|
| quotation_id | uuid → quotation | |
| rfq_line_id | uuid → rfq_line | UQ (tenant_id, quotation_id, rfq_line_id) |
| quoted_quantity | numeric(20,6) **NULL** | |
| quoted_uom_code | text | **as submitted** (may not exist as tenant UOM) |
| quoted_uom_id | uuid → uom **NULL** | resolved UOM; NULL → `incomparable_uom` |
| unit_price | numeric(20,6) **NULL** | NULL → `missing:price` |
| moq | numeric(20,6) **NULL** | |
| lead_time_days | integer **NULL** | |
| is_no_bid | boolean | |
| notes | text **NULL** | |

### quotation_price_break
`quotation_line_id`, `min_quantity numeric(20,6)`, `unit_price numeric(20,6)`; UQ (tenant_id, quotation_line_id, min_quantity).

### quotation_comparison
Immutable snapshot of a deterministic comparison run (FR-PRC-07). **Sens.** C · append-only.
| Column | Type | Notes |
|---|---|---|
| rfq_id | uuid → rfq | |
| target_currency | char(3) | |
| fx_rates_used | jsonb | `[{from,to,rate,valid_on,source}]` |
| algorithm_version | text | |
| result | jsonb | per line × quotation: normalised qty/price/total/landed total, flags, ranks |
| computed_at | timestamptz | |
| selection | jsonb **NULL** | buyer's selection with reasons; written once on award (service) |

### purchase_order
SM-PO. **Owner** procurement · C · mutable with revisions.
| Column | Type | Notes |
|---|---|---|
| po_number | text | UQ |
| supplier_id | uuid → supplier | |
| legal_entity_id | uuid → legal_entity | |
| site_id | uuid → site | |
| delivery_warehouse_id | uuid → warehouse | |
| currency | char(3) | |
| payment_terms_text | text **NULL** | |
| incoterms | text **NULL** | |
| subtotal_amount | numeric(20,4) | |
| tax_amount | numeric(20,4) | |
| freight_amount | numeric(20,4) | default 0 |
| total_amount | numeric(20,4) | `CK = subtotal + tax + freight` |
| status | text | `draft` \| `pending_approval` \| `approved` \| `rejected` \| `sent` \| `acknowledged` \| `partially_received` \| `received` \| `closed` \| `cancelled` |
| revision_no | integer | starts 1 |
| approved_revision_no | integer **NULL** | `CK` PRC-3 for statuses ≥ approved |
| material_hash | text | hash of material fields (APR-3) |
| current_approval_request_id | uuid → approval_request **NULL** | |
| source_rfq_id | uuid → rfq **NULL** | |
| source | text | `manual` \| `quotation` \| `ai_draft` \| `integration` |
| source_agent_run_id | uuid → agent_run **NULL** | |
| sent_at, acknowledged_at, closed_at, cancelled_at | timestamptz **NULL** | |
| cancel_reason | text **NULL** | |
| pdf_document_version_id | uuid → document_version **NULL** | last generated PDF |
IX (tenant_id, supplier_id, status), (tenant_id, status, created_at).

### purchase_order_line
| Column | Type | Notes |
|---|---|---|
| purchase_order_id | uuid → purchase_order | |
| line_no | integer | UQ per PO |
| product_id | uuid → product | required (C-06) |
| description | text | |
| quantity | numeric(20,6) | `CK > 0` |
| uom_id | uuid → uom | |
| quantity_base | numeric(20,6) | |
| unit_price | numeric(20,6) | `CK >= 0` |
| tax_rate | numeric(7,4) | `CK 0..100` (C-11) |
| tax_code | text **NULL** | |
| line_subtotal | numeric(20,4) | round(quantity × unit_price, 4) |
| need_by_date | date | |
| received_qty_base | numeric(20,6) | default 0; INV-9 |
| status | text | `open` \| `partially_received` \| `closed` \| `short_closed` \| `cancelled` |
| short_close_reason | text **NULL** | |
| quotation_line_id | uuid → quotation_line **NULL** | |
| requisition_line_id | uuid → requisition_line **NULL** | |

### purchase_order_revision
Append-only snapshot per revision: `purchase_order_id`, `revision_no` (UQ per PO), `snapshot jsonb` (header + lines), `change_summary jsonb`, `reason text`.

### receipt
SM-RECEIPT.
| Column | Type | Notes |
|---|---|---|
| receipt_number | text | UQ |
| purchase_order_id | uuid → purchase_order | |
| warehouse_id | uuid → warehouse | = PO delivery warehouse (service) |
| delivery_note_ref | text **NULL** | |
| source_document_version_id | uuid → document_version **NULL** | delivery note (WF-12) |
| status | text | `draft` \| `posted` \| `cancelled` \| `reversed` |
| posted_at | timestamptz **NULL** | |
| stock_movement_id | uuid → stock_movement **NULL** | INV-10 `CK` |
| reverses_receipt_id | uuid → receipt **NULL** | for reversal receipts |
| idempotency_key | text **NULL** | UQ (tenant_id, idempotency_key) when set |

### receipt_line
`receipt_id`, `purchase_order_line_id`, `quantity numeric(20,6)` (`CK > 0`), `uom_id`, `quantity_base`, `location_id` → location, `stock_state` (`available` \| `damaged` \| `quarantined`), `notes` **NULL**. UQ (tenant_id, receipt_id, purchase_order_line_id, location_id, stock_state).

---

## H. Approvals

### approval_policy
`document_type` (`requisition`, `purchase_order`, `stock_adjustment`, `supplier`), `name`, `status` (`active`, `inactive`), `current_version_id` → approval_policy_version **NULL**. UQ (tenant_id, document_type) WHERE status = 'active' (one active policy per type in MVP).

### approval_policy_version
Immutable once published (APR-1).
| Column | Type | Notes |
|---|---|---|
| policy_id | uuid → approval_policy | |
| version_no | integer | UQ per policy |
| rules | jsonb | ordered `[{conditions:{legal_entity_ids, site_ids, category_ids, amount_gte:{amount,currency}, supplier_statuses, requester_roles}, steps:[{approver:{type: user|role|team, id, scope}}]}]` validated by JSON schema |
| forbid_self_approval | boolean | default true |
| no_match_behavior | text | `auto_approve` \| `require_admin` (Q-10) |
| published_at | timestamptz **NULL** | |
| published_by | uuid **NULL** | |

### approval_request
SM-APPROVAL_REQUEST.
| Column | Type | Notes |
|---|---|---|
| resource_type | text | |
| resource_id | uuid | polymorphic |
| resource_version | integer | |
| resource_number | text | display |
| policy_version_id | uuid → approval_policy_version | |
| matched_rule_index | integer **NULL** | NULL = no rule matched |
| evaluation_snapshot | jsonb | inputs (amount, converted amount, fx used, attributes) |
| requester_id | uuid → app_user | |
| amount | numeric(20,4) **NULL** | |
| currency | char(3) **NULL** | |
| status | text | `pending` \| `approved` \| `rejected` \| `invalidated` \| `cancelled` \| `blocked` |
| blocked_reason | text **NULL** | `NO_ELIGIBLE_APPROVER` \| `NO_FX_RATE` |
| current_step_no | integer **NULL** | |
| completed_at | timestamptz **NULL** | |
Partial UQ (tenant_id, resource_type, resource_id) WHERE status IN ('pending','blocked') — one live request per resource.

### approval_step
`request_id`, `step_no` (UQ per request), `approver_type` (`user`, `role`, `team`), `approver_ref uuid`, `scope_type`/`scope_id` **NULL**, `status` (`waiting`, `approved`, `rejected`, `skipped`), `resolved_eligible_user_ids uuid[]` (snapshot at activation), `activated_at` **NULL**, `completed_at` **NULL**.

### approval_decision
Append-only. `step_id`, `request_id`, `decided_by` → app_user, `requester_id` (denormalised), `decision` (`approve`, `reject`), `comment text` (`CK` required when reject), `resource_version`. `CK (decided_by <> requester_id) OR NOT forbid_self_snapshot` with `forbid_self_snapshot boolean` copied from the version (APR-2).

---

## I. Documents

### document
Logical document. **Owner** documents · C · mutable · retention per tenant setting.
| Column | Type | Notes |
|---|---|---|
| doc_type | text | `supplier_quotation` \| `delivery_note` \| `purchase_order` \| `invoice` \| `product_catalog` \| `attachment` \| `generated_po_pdf` \| `unknown` |
| title | text | |
| supplier_id | uuid → supplier **NULL** | matched or uploaded-for |
| uploaded_via | text | `web` \| `portal` \| `integration` \| `system` |
| status | text | SM-DOCUMENT: `uploaded` \| `scanning` \| `rejected_malware` \| `queued` \| `extracting` \| `failed` \| `needs_review` \| `accepted` \| `rejected` \| `committed` \| `not_applicable` (plain attachments) |
| current_version_id | uuid → document_version **NULL** | |
| workflow_run_id | uuid → workflow_run **NULL** | |

### document_version
| Column | Type | Notes |
|---|---|---|
| document_id | uuid → document | |
| version_no | integer | UQ per document |
| storage_key | text | `tenants/{tenant}/documents/{uuid}`; UQ |
| original_filename | text | **Sens.** may be P |
| mime_type | text | sniffed, not client-declared |
| size_bytes | bigint | `CK <= 20 MiB` |
| page_count | integer **NULL** | `CK <= 50` |
| sha256 | text | IX (tenant_id, sha256) for duplicate detection |
| scan_status | text | `pending` \| `clean` \| `infected` \| `error` |
| scanned_at | timestamptz **NULL** | |

### extraction_result
`document_version_id`, `schema_name` (`supplier_quotation`, `delivery_note`), `schema_version`, `engine` (OCR/model identifiers), `status` (`succeeded`, `failed`), `raw_output_key text **NULL**` (object storage key of raw OCR JSON), `overall_confidence numeric(5,4) **NULL**`, `error_code **NULL**`, `matches jsonb` (supplier/products/PO/RFQ candidates with scores). Append-only.

### extraction_field
| Column | Type | Notes |
|---|---|---|
| extraction_result_id | uuid → extraction_result | |
| field_path | text | e.g. `lines[2].unit_price`; UQ per result |
| extracted_value | text **NULL** | original, never overwritten |
| normalized_value | jsonb **NULL** | typed value after normalisation |
| confidence | numeric(5,4) **NULL** | |
| source_page | integer **NULL** | |
| source_bbox | jsonb **NULL** | `[x0,y0,x1,y1]` normalised |
| validation_errors | jsonb **NULL** | |
| review_status | text | `pending` \| `accepted` \| `edited` \| `rejected` |
| final_value | jsonb **NULL** | accepted or corrected value |

### review_decision
Append-only. `extraction_field_id` **NULL** (NULL = document-level decision), `document_version_id`, `decision` (`accept`, `edit`, `reject`, `reprocess`, `confirm_commit`), `previous_value jsonb **NULL**`, `new_value jsonb **NULL**`, `comment **NULL**`.

### document_link
Links documents to business records. `document_id`, `resource_type`, `resource_id`, `link_type` (`attachment`, `source`, `created`). Partial UQ (tenant_id, document_id) WHERE link_type = 'created' (DOC-1).

---

## J. Workflows

### workflow_definition (global seed + tenant enablement)
`code` UQ (e.g. `rfq_lifecycle`, `document_pipeline`, `connector_sync`, `inventory_reconciliation`, `approval_reminder`), `version text`, `temporal_workflow_type`, `task_queue`, `description`, `is_enabled`. Global table; tenant-specific config lives in owning modules.

### workflow_run
Business-visible mirror (SM-WORKFLOW_RUN). **Sens.** I.
| Column | Type | Notes |
|---|---|---|
| definition_code | text | FK workflow_definition(code) |
| temporal_workflow_id | text | UQ (tenant_id, temporal_workflow_id), e.g. `rfq:{id}` |
| temporal_run_id | text **NULL** | |
| business_ref_type | text | |
| business_ref_id | uuid | |
| status | text | `scheduled` \| `running` \| `waiting_for_human` \| `completed` \| `failed` \| `cancelled` |
| last_error_code | text **NULL** | no sensitive payloads |
| started_at, finished_at | timestamptz **NULL** | |

---

## K. AI

### tenant_ai_policy
One row per tenant. `enabled boolean` default false, `allowed_providers text[]` default `{}` (FR-AI-02), `allowed_models jsonb`, `monthly_budget_amount numeric(20,4) **NULL**`, `budget_currency **NULL**`, `allow_audio_retention boolean` false, `redaction_profile text` (`strict` default). UQ (tenant_id).

### agent (global) / agent_version (global)
`agent`: `code` UQ (`inventory`, `procurement`, `supplier`), `name`, `purpose`. `agent_version`: `agent_id`, `version` UQ per agent, `prompt_template_ref`, `model_policy jsonb`, `autonomy_level` (`read`, `draft`; `CK` ≤ draft in MVP), `eval_status` (`not_evaluated`, `passed`, `failed`), `eval_report_ref **NULL**`, `enabled boolean` (`CK NOT enabled OR eval_status = 'passed'`). Tenant enablement: `tenant_agent_setting` (tenant_id, agent_id, enabled, pinned_version_id **NULL**).

### tool (global) / agent_tool (global)
`tool`: `code` UQ (e.g. `replenishment.calculate`), `version`, `input_schema jsonb`, `output_schema jsonb`, `risk` (`read`, `draft`, `write`), `required_permission` → permission(code), `timeout_ms`, `rate_limit_per_min`, `idempotent boolean`, `enabled boolean`. `agent_tool`: (agent_version_id, tool_id) PK.

### agent_run
One user request handled by an agent. **Sens.** C/P · append-only except status/ended fields.
| Column | Type | Notes |
|---|---|---|
| agent_version_id | uuid → agent_version | |
| user_id | uuid → app_user | on-behalf-of |
| conversation_id | uuid | id in `ai_runtime` (owned by ai-engine) |
| channel | text | `web_chat` \| `voice` |
| status | text | `running` \| `completed` \| `failed` \| `cancelled` \| `budget_exceeded` |
| tool_call_count | integer | `CK <= 8` (budget) |
| started_at, ended_at | timestamptz | |
| correlation_id | text | |

### tool_execution
Append-only. `agent_run_id`, `tool_id`, `tool_version`, `arguments_redacted jsonb`, `idempotency_key` (UQ per tenant), `policy_decision_id` → policy_decision, `status` (`denied`, `needs_approval`, `succeeded`, `failed`), `result_refs jsonb` (record ids, not full data), `error_code **NULL**`, `latency_ms`.

### policy_decision
Append-only. `agent_run_id **NULL**`, `actor_user_id`, `tool_code`, `outcome` (`allow`, `deny`, `needs_approval`), `reason_codes text[]`, `policy_version text`, `inputs_snapshot jsonb` (redacted).

### model_usage
Append-only, reported by gateway. `agent_run_id **NULL**`, `purpose` (`agent`, `extraction`, `embedding`), `provider`, `model`, `prompt_template_ref **NULL**`, `input_tokens`, `output_tokens`, `latency_ms`, `cost_amount numeric(20,6)`, `cost_currency`, `status` (`ok`, `error`, `timeout`, `rate_limited`), `error_code **NULL**`. IX (tenant_id, created_at).

### ai_feedback
`agent_run_id`, `user_id`, `rating` (`up`, `down`), `reason_code **NULL**`, `comment **NULL**` (P).

---

## L. Integrations

### integration
SM-CONNECTOR. **Sens.** I (secret only as reference).
| Column | Type | Notes |
|---|---|---|
| connector_type | text | `fake_erp`, `<erp_code>` |
| name | text | |
| status | text | `configured` \| `validating` \| `active` \| `degraded` \| `paused` \| `failed` \| `disconnected` |
| config | jsonb | non-secret settings (base URL from allowlist, company code) |
| secret_ref | text | secrets-manager reference; never a secret value |
| source_of_truth | jsonb | per entity: `{direction, mastered_here_fields, mastered_there_fields}` |
| last_successful_sync_at | timestamptz **NULL** | |
| last_error_summary | text **NULL** | redacted |

### field_mapping
`integration_id`, `entity`, `version` (UQ per integration+entity), `mapping jsonb`, `is_active`.

### external_id_map
`integration_id`, `entity`, `external_id text`, `internal_id uuid`, `external_version text **NULL**`, `last_synced_at`. UQ (tenant_id, integration_id, entity, external_id) and UQ (tenant_id, integration_id, entity, internal_id).

### sync_job
`integration_id`, `kind` (`initial`, `incremental`, `outbound`, `reconciliation`, `replay`), `entity`, `status` (`queued`, `running`, `succeeded`, `partially_failed`, `failed`, `cancelled`), `cursor_before **NULL**`, `cursor_after **NULL**`, `counts jsonb`, `workflow_run_id **NULL**`, `started_at`, `finished_at **NULL**`.

### sync_record
`sync_job_id`, `entity`, `external_id **NULL**`, `internal_id **NULL**`, `direction` (`inbound`, `outbound`), `status` (`succeeded`, `skipped`, `failed`, `dead_letter`, `replayed`), `attempts smallint`, `error_code **NULL**`, `error_detail text **NULL**` (redacted), `payload_ref text **NULL**` (object storage key of redacted payload, never full sensitive payload in DB). IX (tenant_id, status) WHERE status = 'dead_letter'.

### sync_conflict
`sync_record_id`, `entity`, `internal_id`, `field`, `our_value jsonb`, `their_value jsonb`, `status` (`open`, `kept_ours`, `accepted_theirs`, `dismissed`), `resolved_by **NULL**`.

---

## M. Notifications and analytics

### notification
`recipient_membership_id`, `type`, `title` (no prices/personal data, FR-NTF-02), `resource_type`, `resource_id`, `status` (`unread`, `read`, `archived`), `read_at **NULL**`, `dedupe_key` UQ (tenant_id, recipient_membership_id, dedupe_key). Email delivery columns (`email_status`, `email_attempts`) MVP+.

### notification_preference
`membership_id`, `type`, `channel` (`in_app`, `email`), `enabled`. UQ (tenant_id, membership_id, type, channel).

### kpi_definition (global seed, tenant overrides FUT)
`code` UQ, `name`, `formula_text`, `sources text[]`, `time_window`, `currency_treatment`, `uom_treatment`, `known_limitations`, `version`.

---

## N. Coverage check (playbook Prompt 4 entity list)

Tenant ✔ · Organization ✔ · LegalEntity ✔ · Site ✔ · User ✔ (`app_user` + `membership`) · Role ✔ · Permission ✔ · Team ✔ · Product ✔ · SKU ✔ (= `product`, C-02) · Category ✔ · UOM ✔ · Supplier ✔ · SupplierContact ✔ · SupplierContract ✔ · Warehouse ✔ · Bin ✔ (`location`) · StockBalance ✔ · StockLedger ✔ · StockReservation ✔ · Requisition ✔ · RequisitionLine ✔ · RFQ ✔ · RFQSupplier ✔ · Quotation ✔ · QuotationLine ✔ · PurchaseOrder ✔ · POLine ✔ · Receipt ✔ · ReceiptLine ✔ · Approval ✔ (`approval_*`) · WorkflowDefinition ✔ · WorkflowRun ✔ · Document ✔ · DocumentVersion ✔ · ExtractionResult ✔ · Agent ✔ · AgentRun ✔ · ToolExecution ✔ · ModelUsage ✔ · Integration ✔ · SyncJob ✔ · AuditEvent ✔
