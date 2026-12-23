# Suppliers and onboarding (Prompt 12)

Supplier records, contacts, addresses, configurable identifiers, approved categories, product
cross-references, scorecard data and the supplier portal boundary. Requirements: FR-SUP-01..05,
FR-CAT-04/06, WF-03, SM-SUPPLIER, NFR-ISO-07 ([PRD/SRS](../02-prd-srs/prd-srs.md)). Tables:
migration M08 ([data dictionary §D](../04-data-model/data-dictionary.md#d-suppliers)). Endpoints:
[endpoint catalogue §3](../05-api/endpoint-catalog.md#3-suppliers).

Code: `apps/api/src/scai/suppliers/` (`service.py`, `crossrefs.py`, `identifiers.py`, `router.py`,
and `api.py` for other modules). Screens: `apps/web/src/app/(app)/suppliers/`.

## 1. Decisions at the Prompt 12 review

| Topic | Decision |
|---|---|
| Approval | Simple `approve` / `reject` commands gated by `supplier:approve`. The approval engine (Prompt 20) takes over later behind the same endpoints. |
| Portal link | `membership.supplier_id` links a portal member to its one supplier (no `supplier_user_link` table). The plan assumed Prompt 9 already had this column; it did not, so M08 adds it with a foreign key and `CHECK (kind = 'supplier' OR supplier_id IS NULL)`. |
| Portal invitations | Prompt 32 (portal). Prompt 12 builds and tests only the access boundary. |
| Documents | Prompt 16 (shared document tables). Suppliers have a notes field only. |
| Scorecard | A typed per-period table (`supplier_scorecard`) instead of one JSON column. |

## 2. Rules

| Rule | Where it is enforced |
|---|---|
| Supplier code unique per tenant, ignoring case (`409 DUPLICATE_CODE`) | unique index `supplier_code_uq` + service |
| Identifier fields (tax and registration numbers) come from tenant configuration: key, label, required, optional full-match format, countries it applies to (empty = all), duplicate check. **No country rule is in code.** | `identifiers.py`, `tenant_settings.supplier_identifier_fields` |
| Unknown identifier keys, values for another country, and format mismatches are field errors (`identifiers.<key>`). Required fields are enforced on **submit**, so drafts can be saved incomplete. | `identifiers.validate` |
| Possible duplicates on create: same normalised identifier value (letters and digits, upper case) on a field with duplicate check, or a legal name with trigram similarity ≥ 0.5 (proposed; tune with real data). The create returns `409 POSSIBLE_DUPLICATE` naming the candidates; sending `acknowledge_duplicates` with a `duplicate_reason` creates it and records the reason. `POST /suppliers:check-duplicates` gives the same answer while typing. | `service.find_duplicates` |
| Lifecycle per SM-SUPPLIER (below). A reason is required to reject and to suspend. | `service.TRANSITIONS` + `CHECK` on `status_reason` |
| Nobody approves or rejects a supplier they submitted (`403 SELF_APPROVAL_FORBIDDEN`). | `service.change_status` |
| A supplier cannot change while `pending_approval` or once `archived` (`409`). | `service._require_editable` |
| Contacts, addresses and approved categories are part of the supplier: they take `If-Match` with the supplier's version and bump it. One primary contact; one default address per type. | service + partial unique indexes |
| Contact details are personal data: audit entries name the contact id, never the name, email or phone. Events carry ids, code and status only. | service, event schemas |
| Cross-references: the purchase unit must be one of the product's units with the `purchase` purpose (`422 UOM_NOT_ALLOWED`); supplier SKU unique per supplier ignoring case; at most one preferred supplier per product (marking one clears the other); `last_quoted_*` is read-only (set by accepted quotations, Prompt 18); never deleted, only `inactive`. | `crossrefs.py` + indexes |
| Only `approved` suppliers may go on RFQs or POs (`422 SUPPLIER_NOT_APPROVED`), and where configured only for their approved categories or subcategories (`422 SUPPLIER_CATEGORY_NOT_APPROVED`). | `suppliers.api.require_approved`, `require_category` — the checks Prompts 17 and 19 call |
| Archiving is blocked while RFQs or POs are open. | `service._require_no_open_commitments` — empty until those tables exist (Prompts 17, 19) |

```text
draft --submit--> pending_approval --approve--> approved --suspend(reason)--> suspended
                       |                           ^                              |
                       +--reject(reason)--> rejected --revise--> draft             +--reinstate--> approved
draft | rejected | approved | suspended --archive--> archived (final)
```

## 3. Authorization

Suppliers are shared across the tenant (scope `T`): reading needs `supplier:read` in any scope;
changing needs the permission **tenant-wide** (a buyer scoped to one legal entity can read only).

| Permission | Roles | Allows |
|---|---|---|
| `supplier:read` | every internal role | read suppliers, cross-references, scorecard, identifier fields |
| `supplier:create`, `supplier:update` | buyer | create, edit, submit, revise; contacts, addresses, categories, cross-references |
| `supplier:manage_status` | buyer, tenant_admin | suspend, archive |
| `supplier:approve` | approver, tenant_admin | approve, reject, reinstate |
| `tenant:configure` | tenant_admin | change the identifier fields |
| `supplier_profile:read`, `supplier_profile:update` | supplier_user (portal) | own supplier profile; own contacts and addresses |

**Portal boundary.** `/portal/v1` accepts only portal tokens (audience `scai-portal`) of supplier
memberships. The supplier comes from `membership.supplier_id` on the server, never from the
request; a member without one, or whose supplier is archived, is refused at sign-in
(`SUPPLIER_NOT_LINKED`, `SUPPLIER_ARCHIVED`, audited). Portal endpoints have no supplier id in the
path, and a contact or address id of another supplier returns `404`. The portal view leaves out
internal notes, reviewers, reasons and approved categories.

## 4. Concurrency, retries, audit and events

- `ETag`/`If-Match` on every change (`428` missing, `412` stale); concurrent edits of one supplier
  let exactly one through. Creates accept `Idempotency-Key`.
- Status commands are not idempotency-keyed: `If-Match` already makes a retry safe (a repeat gets
  `412` or `409`, never a second transition).
- Audit actions `supplier.*` (see `scai.audit.catalog`). Outbox events `supplier.created`,
  `supplier.updated` (`changed_fields`, e.g. `["contacts"]`) and `supplier.status_changed`
  (`action`, `previous_status`, `reason`). Schemas: `apps/api/src/scai/suppliers/events/schemas/`.

## 5. Module boundary

Repository rule 5 is now enforced: `scai.catalog` and `scai.suppliers` import each other only
through `scai.catalog.api` and `scai.suppliers.api` (import-linter `protected` contract in
`pyproject.toml`). Shared error helpers moved to `scai.platform.problems`, and
`authz.require_tenant_wide` serves both modules.

## 6. Demo data and tests

- `make db-seed` configures example identifier fields for Acme (VAT for DE/GB/NL, tax ID for US,
  registration number for all — examples, not legal rules) and 8 synthetic suppliers in every
  status, with contacts, addresses, categories and cross-references. New demo users (run
  `make keycloak-reset` once): `sourcing@acme.example` (buyer, tenant-wide), `approver@acme.example`
  (approver) and the portal user `supplier@acme.example` (supplier NWB; there is no portal UI until
  Prompt 32).
- API: `apps/api/tests/integration/test_suppliers.py` (26 tests: identifiers, duplicates,
  lifecycle, self-approval, versions and concurrency, contacts/addresses/categories,
  cross-references, permissions, tenant isolation, RLS, audit and events, scorecard, portal
  boundary) and `apps/api/tests/test_suppliers_unit.py`.
- Browser: `tests/e2e/specs/suppliers.spec.ts` (create and submit, duplicate warning, approve as a
  second user, read-only buyer).

## 7. Not in this slice

- Portal invitations and portal screens (Prompt 32); supplier documents (Prompt 16).
- The scorecard computation job (needs receipts and quotations, Prompts 18–19); the UI shows the
  stored periods.
- Duplicate checks on edit (only on create, per FR-SUP-03).
- `require_approved` / `require_category` are used from Prompt 17; they are covered by tests there.
