# Warehouses and locations (Prompt 13)

Warehouses, their storage locations (zone → aisle → rack → bin), system locations, location
attributes and warehouse-level access. Requirements: FR-WH-01..04, TC-WH-01..04
([PRD/SRS](../02-prd-srs/prd-srs.md)). Tables: migration M09, file `0008_m09_warehouses.py`
([data dictionary §E](../04-data-model/data-dictionary.md#e-warehouses)). Endpoints:
[endpoint catalogue §4](../05-api/endpoint-catalog.md#4-warehouses-and-locations).

Code: `apps/api/src/scai/warehouses/` (`service.py` for warehouses, `locations.py`, `stock.py`,
`router.py`, and `api.py` for other modules). Screens: `apps/web/src/app/(app)/warehouses/`.

## 1. Decisions at the Prompt 13 review

| Topic | Decision |
|---|---|
| Code uniqueness | A location code is unique among its siblings (ignoring case); the derived `full_path_code` is unique in the warehouse. Every rack can have a bin `01`. FR-WH-02's "unique within a warehouse" holds for the full path. |
| "Assignment" | People ↔ warehouses: role assignments scoped to one warehouse, plus a "who has access" panel. Product ↔ default location (put-away) waits for the inventory prompts. |
| Who manages locations | `location:manage` and `warehouse:manage` go to tenant admins only by default; every internal role reads. Operators updating bins needs custom roles (later). |
| Attributes | Generic key/value pairs (text, whole number or yes/no; up to 30). Typed capacity, weight or temperature fields wait for a requirement (data dictionary: MVP+). |
| Bulk creation | Included: up to 200 numbered locations under one parent per request, all or nothing. |

## 2. Rules

| Rule | Where it is enforced |
|---|---|
| A warehouse belongs to an active site; its legal entity is the site's. The code is unique per tenant ignoring case (`409 DUPLICATE_CODE`) and **never changes**, because every location path starts with it. Timezone defaults to the site's and must be an IANA name. | `service.create_warehouse`, `warehouse_code_uq` |
| Creating a warehouse creates `RECEIVING`, `QUARANTINE` and `TRANSIT` system locations in the same transaction and links them as the warehouse defaults (TC-WH-04). | `service.create_warehouse`; deferrable composite FKs keep the defaults inside the same warehouse |
| Levels rank zone < aisle < rack < bin. A parent ranks above its child; levels in between are optional, so a warehouse can have bins only (TC-WH-01). Ranking also rules out cycles when a location moves. | `locations._parent` |
| A parent must be in the same warehouse, active and not a system location. | `locations._parent` + composite FK `(tenant_id, warehouse_id, parent_id)` |
| Codes: letters, digits, `.` and `_` (no `-`, which separates path segments), up to 32 characters. Unique among siblings ignoring case; `full_path_code` (for example `CHI1-A-03-R2-B05`) unique in the warehouse (TC-WH-02). | schemas, `CHECK`, `location_sibling_code_uq` (`NULLS NOT DISTINCT`), `location_path_uq` |
| System locations are top-level stockable bins. Only their name and attributes change; they are never deactivated, moved, deleted or made non-stockable. | `CHECK` on `location`, `locations.update_location`, `deactivate_location`, `delete_location` |
| Once inventory has used a location (`referenced_at`, set by `warehouses.api.mark_referenced` from Prompt 14), it **and every location above it** keep their code and place: rename and move return `409 LOCATION_REFERENCED`, and so does delete (TC-WH-03). Name, attributes and deactivation stay possible. | `locations._subtree_referenced` |
| Renaming or moving recomputes the paths (and bumps the versions) of everything below, in the same transaction. | `locations.update_location` |
| Deactivating needs every child inactive and a zero balance (`409 LOCATION_HAS_STOCK`); reactivating needs an active parent; no new children under an inactive parent. | `locations.deactivate_location`, `reactivate_location`, `_parent` |
| Delete is for mistakes only: never used, no children, not a system location. | `locations.delete_location` |
| Warehouse status: active ⇄ inactive, either → archived (final). Deactivating or archiving is refused while it holds stock (`409 WAREHOUSE_HAS_STOCK`). An archived warehouse and its locations no longer change; an inactive one can still be organised. | `service.TRANSITIONS`, `_managed_warehouse` |
| Stock checks | `stock.py` answers "no stock" until the inventory module (Prompt 14) replaces it with a balance query. The call sites, error codes and messages are in place. |
| Stock may later be posted only to an active, stockable location in an active warehouse. | `warehouses.api.require_stockable_location` (used from Prompt 14) |

## 3. Authorization

Warehouse permissions are **scoped** (`WH`): a grant on the tenant, the warehouse's legal entity,
its site or the warehouse itself covers it.

| Permission | Roles | Allows |
|---|---|---|
| `warehouse:read` | every internal role | list and read warehouses and their locations |
| `warehouse:manage` | tenant_admin | create (needs a grant above warehouse level that covers the site), rename, change timezone, deactivate, reactivate, archive |
| `location:manage` | tenant_admin | create, bulk-create, change, move, deactivate, reactivate, delete locations |

- Lists filter in SQL by the caller's scopes; a warehouse outside every read scope is `404`,
  whether it exists in another site, another legal entity or another tenant. Reading but not
  managing gives `403` on changes.
- **Warehouse-scoped role assignments are now enabled** (`POST /users/{id}/role-assignments` with
  `scope_type: warehouse`). The warehouse must exist in the tenant and not be archived; the
  granter's `role:assign` must cover it, so a site admin can grant only for warehouses of their
  site.
- `GET /warehouses/{id}/access` (needs `user:read` and read access to the warehouse) lists internal
  members whose assignments reach the warehouse: tenant-wide ones and those on its legal entity,
  site or the warehouse itself.

## 4. Concurrency, retries, audit and events

- `ETag`/`If-Match` on every change (`428` missing, `412` stale). Creates and bulk creates accept
  `Idempotency-Key`. Status commands are not idempotency-keyed: `If-Match` already makes a retry
  safe (endpoint catalogue updated from "req" to match).
- Every location change first locks the warehouse row (`FOR NO KEY UPDATE`), so a move that
  rewrites paths never races a concurrent insert under one of the moved locations. Concurrent
  creates of the same code under one parent let exactly one through (tested).
- Audit actions `warehouse.*` and `location.*` (category `warehouse`). Outbox events
  `warehouse.created`, `warehouse.updated` (`changed_fields`), `warehouse.status_changed`
  (`action`, `previous_status`) and `location.deactivated`. Schemas:
  `apps/api/src/scai/warehouses/events/schemas/`.

## 5. Module boundary

`scai.warehouses` joins the import-linter `protected` contract. Identity uses
`scai.warehouses.api` to validate warehouse grants and list access; the warehouses module reads
sites through `scai.tenancy.repository` (tenancy is platform-level, not protected).

## 6. Demo data and tests

- `make db-seed` adds `CHI1` (Chicago site: 2 zones × 2 aisles × 2 racks × 4 bins) and `HAM1`
  (Hamburg site: bins `B001`–`B020` only), each with its system locations. New demo user (run
  `make keycloak-reset` once): `operator@acme.example`, warehouse operator scoped to `CHI1` only.
- API: `apps/api/tests/integration/test_warehouses.py` (18 tests: system locations, code rules,
  status, paging, hierarchy, sibling uniqueness, concurrency, rename/move, attributes, used
  locations, deactivate/delete rules, bulk create and replay, scoped readers, site admin,
  warehouse-scoped grants and access list, tenant isolation, RLS, audit and events) and
  `apps/api/tests/test_warehouses_unit.py`.
- Browser: `tests/e2e/specs/warehouses.spec.ts` (create a warehouse and build locations; duplicate
  code; deactivate and delete; search; edit a location; grant and remove a warehouse role; the
  scoped operator sees one warehouse and no change controls).

## 7. Not in this slice

- Stock balances and the real `LOCATION_HAS_STOCK` / `WAREHOUSE_HAS_STOCK` checks, and setting
  `referenced_at` (Prompt 14).
- Default put-away locations per product, location capacity and typed attributes.
- Moving a location to another warehouse (create a new one instead).
- Custom roles that let operators manage bins.
