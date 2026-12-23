# Product catalog (Prompt 11)

Units of measure, a category tree with typed attributes, products (one stockable SKU per row),
their alternate units and barcodes. Requirements: FR-CAT-01..06, WF-02, TC-CAT-01/03/05
([PRD/SRS](../02-prd-srs/prd-srs.md)). Tables: migration M07
([data dictionary §C](../04-data-model/data-dictionary.md#c-catalog)). Endpoints:
[endpoint catalogue §2](../05-api/endpoint-catalog.md#2-catalog).

Code: `apps/api/src/scai/catalog/` (`uoms.py`, `categories.py`, `products.py`, `attributes.py`,
`quantities.py`, `router.py`). Screens: `apps/web/src/app/(app)/catalog/`.

## 1. Rules

| Rule | Where it is enforced |
|---|---|
| SKU unique per tenant, ignoring case (`abc-1` = `ABC-1` → `409 DUPLICATE_SKU`) | unique index `product_sku_uq (tenant_id, lower(sku))`; the service turns the violation into a field error |
| SKU, unit and category codes: `^[A-Za-z0-9._/-]{1,64}$` | request model + `CHECK` |
| Barcodes unique per tenant; EAN-13 / UPC-A / GTIN-14 must have a valid check digit | unique constraint + service |
| Every product has exactly one base unit, factor 1 | created with the product; partial unique index `product_uom_base_uq`; `CHECK (NOT is_base OR factor_to_base = 1)` |
| Factors are exact decimals > 0 (`numeric(20,10)`); quantities and costs travel as JSON **strings** — a JSON number with a fraction is rejected | `DecimalStr` in `quantities.py` |
| A factor is **locked** once a transaction uses the unit; locked factors, and the base unit of a product with locked units, cannot change (`409 UOM_FACTOR_LOCKED`) | `products.lock_units()` — called by inventory and procurement from Prompt 14 in the same transaction as the first use |
| A unit's `decimal_places` cannot shrink while non-archived products use it | `uoms.update_uom` |
| Categories: at most 6 levels; a category cannot move under itself; moving rewrites the subtree's `path` and `depth` in one statement | `categories.py` + `CHECK (depth BETWEEN 0 AND 5)` |
| Attributes are typed (`text`, `number`, `boolean`, `enum`), inherited by subcategories, and cannot be redefined by a descendant | `attributes.py` |
| Product attributes are validated against the category's effective schema: unknown keys, wrong types, missing required values and values outside an enum are field errors (`attributes.<key>`); numbers are stored as decimal strings | `attributes.validate` |
| A category change (move or attribute schema) that would make a non-archived product invalid, or clash with a descendant's attribute, is rejected with the affected SKUs | `categories._revalidate` |
| A category or unit cannot be archived while non-archived products use it | services |
| Cost and currency go together | request + `CHECK` |
| Products are never deleted: `active ⇄ inactive → archived` (final). Archived products are read-only, hidden from the default list, and still readable by id for history | `TRANSITIONS` in `products.py` |
| Only **active** products may go on new requisitions, RFQs, POs or movements (`422 PRODUCT_INACTIVE`, TC-CAT-05) | `products.require_orderable()` — the check later prompts call; it has no endpoint of its own |

Conversion (`POST /products/{id}:convert-quantity`) goes through the base unit and **never rounds
silently**. A quantity with more decimals than its source unit allows is rejected. The response
reports `exact` (false only when the result does not terminate within 20 decimal places) and
`fits_target_precision` (false when the target unit cannot hold the result, e.g. 6 EA → 0.5 CS).
How stock quantities are rounded is decided in Prompt 14.

## 2. Authorization

The catalog is shared across the tenant (scope `T`).

| Permission | Granted to (system roles) | Allows |
|---|---|---|
| `catalog:read` | every internal role | read units, categories, products; conversion |
| `catalog:manage` | catalog_manager | create/change/archive units and categories |
| `product:create` | catalog_manager | create products |
| `product:update` | catalog_manager | change products, their units, barcodes and status |

Writes need the permission **tenant-wide**: a catalog manager scoped to one legal entity can read
but not change the shared catalog. Records of another tenant return `404`. The screens hide
buttons the user cannot use (from `GET /me/permissions`); the API checks every request regardless.

## 3. Concurrency and retries

- Every resource returns `ETag: "v{version}"`; `PATCH` and commands need `If-Match` (`428` if
  missing, `412 VERSION_CONFLICT` if stale). Unit changes on a product take **the product's**
  version and bump it, so two people editing a product's units cannot overwrite each other.
- `POST` creates accept `Idempotency-Key` (`scai.platform.idempotency`). A retry with the same key
  and body returns the stored response with `Idempotent-Replayed: true`; the same key with another
  body is `422 IDEMPOTENCY_KEY_REUSED`; a request that failed rolled back its key, so it can be
  retried. The new-product screen sends a fresh key per form, so a double submit creates one
  product. Keys expire after 24 hours (purging expired rows is a later operations task).
- Concurrent creates of one SKU: one `201`, the rest `409` (unique index).

## 4. Audit and events

Every change is audited (`catalog.*` actions in `scai.audit.catalog`) with a change summary.
Product changes also write an event to `outbox_event` in the same transaction:
`product.created`, `product.updated` (`changed_fields`), `product.status_changed`
(`previous_status`). Payloads carry ids, SKU and status only; schemas are in
`apps/api/src/scai/catalog/events/schemas/`. **No relay publishes them yet**: the relay to
RabbitMQ arrives with the first consumer (decision at the Prompt 11 review). The API role can
append to the outbox but not read, change or delete it.

## 5. Demo data and tests

- `make db-seed` adds a synthetic MRO catalog to the Acme tenant (6 units, 6 categories, 19
  products with alternate units and internal barcodes) and the user `catalog@acme.example`
  (catalog manager). After pulling this change run `make keycloak-reset` once so the local
  identity provider has the new user.
- API: `apps/api/tests/integration/test_catalog.py` (rules, permissions, tenant isolation,
  idempotency, concurrent edits, audit and outbox) and `apps/api/tests/test_catalog_unit.py`.
- Browser: `tests/e2e/specs/catalog.spec.ts` — `make test-e2e` against `make stack-up`.

## 6. Not in this slice

- Supplier cross-references and the product list's `supplier_id` filter were added in Prompt 12
  ([suppliers.md](suppliers.md)).
- `embedding` column for semantic search — Prompt 21, once the embedding model is chosen.
- CSV import (MVP+), product variants (choice C-02), editing a category's code, un-archiving.
- The outbox relay and the purge of expired idempotency keys and published events.
