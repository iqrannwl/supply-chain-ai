# SupplyChain AI — Event standards and catalogue (Prompt 5)

Status: **DRAFT — awaiting review**. Architecture: [§3.2 event flow](../03-architecture/architecture.md), [ADR-0003](../03-architecture/adr/0003-rabbitmq-outbox.md). Tables: `outbox_event`, `inbox_event` ([data dictionary §B](../04-data-model/data-dictionary.md)).

Events tell other modules that **something already happened**. They are never used to ask another module to do something that must succeed for the original command to be valid; that is a synchronous call inside the transaction.

---

## 1. Envelope

```json
{
  "event_id": "0193f3a8-2c1d-7e4f-8a9b-0c1d2e3f4a5b",
  "event_type": "po.approved",
  "schema_version": 1,
  "tenant_id": "0193…",
  "occurred_at": "2027-01-05T10:15:30.123Z",
  "aggregate": { "type": "purchase_order", "id": "0193…", "version": 7 },
  "actor": { "type": "user", "id": "0193…", "on_behalf_of_user_id": null },
  "correlation_id": "01JFZ8X3Q4M7K2N9P5R6S8T0VW",
  "causation_id": "0193…",
  "source": "api",
  "payload": { "po_number": "PO-2027-000045", "revision_no": 2, "supplier_id": "0193…", "total_amount": "10450.0000", "currency": "USD" }
}
```

| Field | Rule |
|---|---|
| `event_id` | UUIDv7; unique; used by consumers for dedupe. |
| `event_type` | `<aggregate>.<past_tense_verb>` in snake_case, e.g. `receipt.posted`. |
| `schema_version` | Integer per event type. |
| `tenant_id` | Always present. Consumers set tenant context from it **and** verify it matches the aggregate they load (never trust it for cross-tenant access). |
| `aggregate.version` | The aggregate's `version` after the change; consumers ignore events older than what they have already applied. |
| `actor` | Same vocabulary as audit `actor_type`. |
| `correlation_id` / `causation_id` | Correlation from the originating request; causation = the event or command id that caused this one. |
| `payload` | **Minimal**: identifiers, new status, and a few fields consumers commonly need. No secrets, no personal contact details, no document contents, no full line arrays (consumers fetch via the owning module's interface if needed). Decimals as strings. |

AMQP transport: topic exchange `domain.events`, routing key = `event_type`, `content_type=application/json`, `message_id=event_id`, header `tenant_id`, persistent delivery, publisher confirms.

## 2. Schema versioning

- Event payload schemas are JSON Schema files in `apps/api/src/scai/<module>/events/schemas/<event_type>.v<N>.json`, registered in a catalogue that CI validates against producers' test fixtures.
- **Additive** changes (new optional fields) keep the version. **Breaking** changes publish `v<N+1>` **alongside** `v<N>` until all consumers migrate (outbox writes both versions; dual-publish window documented in the PR).
- Consumers must ignore unknown fields and must reject (dead-letter) versions they do not support, never guess.

## 3. Producing (transactional outbox)

1. Domain service performs the change and calls `events.record(ctx, Event(...))` in the **same DB transaction**; this inserts `outbox_event`.
2. `outbox-relay` polls `SELECT … WHERE published_at IS NULL ORDER BY created_at LIMIT 500 FOR UPDATE SKIP LOCKED`, publishes with confirms, sets `published_at`.
3. If publishing fails, the row stays unpublished and is retried; alert when the oldest unpublished event is older than 60 s (proposed).
4. Ordering: best effort by `created_at`; not guaranteed. Consumers rely on `aggregate.version`.
5. Outbox rows are retained 30 days after publish for replay (`scai outbox replay --event-type --from --to`, an operator command, audited).

## 4. Consuming

| Rule | Detail |
|---|---|
| Queue per consumer | `q.<consumer>.<purpose>` bound to the routing keys it needs, e.g. `q.notifications.approvals` ← `approval.requested`, `approval.decided`. |
| Idempotency | In one transaction: insert `inbox_event(consumer, event_id)` (conflict → ack and skip) + apply the effect via the owning module's interface. |
| Tenant context | Build `RequestContext` with `tenant_id` and a system actor `consumer:<name>`; RLS applies. |
| Retries | Transient failures: nack → retry queue with delays 10 s, 1 min, 5 min, 30 min, 2 h (5 attempts, proposed) via per-delay TTL queues. |
| Dead letter | After the final attempt or on a non-retryable error (schema version unsupported, validation): route to `dlq.<consumer>`, log with event_id/type/tenant (no payload contents), raise an alert. |
| DLQ handling | Ops UI/CLI lists DLQ messages with redacted payload; actions: replay (republish to the consumer's queue), discard with reason (audited). DLQ retention 14 days after alert. |
| Prefetch | Small (10) to keep fairness across tenants; consumers never hold DB transactions while waiting on external calls. |
| Poison isolation | One tenant's failing messages do not block others (no single-active-consumer ordering in MVP). |

## 5. Event catalogue (MVP)

| Event type | Producer module | Payload (beyond envelope) | Consumers (MVP) |
|---|---|---|---|
| `tenant.provisioned` | tenancy | `slug` | notifications (welcome), analytics |
| `user.invited` / `user.deactivated` | identity | `membership_id`, `kind` | notifications, audit search index (FUT) |
| `role.assignment_changed` | authz | `membership_id`, `role_code`, `scope` | authz cache invalidation |
| `product.created` / `product.updated` / `product.status_changed` | catalog | `sku`, `status` | integrations (outbound if mastered here), AI embedding refresh |
| `supplier.created` / `supplier.updated` / `supplier.status_changed` (v1, built in Prompt 12; one status event with `action` = submit, approve, reject, revise, suspend, reinstate, archive replaces the per-transition names) | suppliers | `supplier_id`, `code`, `status`; `changed_fields` (updated); `previous_status`, `action`, `reason` (status_changed) | notifications, procurement (withdraw open RFQ invitations on suspend), integrations |
| `warehouse.created` / `warehouse.updated` / `warehouse.status_changed` / `location.deactivated` (v1, built in Prompt 13) | warehouses | `warehouse_id`, `code`, `site_id`, `status`; `changed_fields` (updated); `previous_status`, `action` (status_changed); `location_id`, `full_path_code` (location.deactivated) | analytics |
| `inventory.movement_posted` | inventory | `movement_id`, `movement_type`, `warehouse_id`, `product_ids[]`, `source_type`, `source_id` | analytics projections, integrations (outbound receipts/adjustments if configured), AI cache invalidation |
| `inventory.movement_reversed` | inventory | `movement_id`, `reverses_movement_id` | analytics, integrations |
| `inventory.adjustment_pending_approval` | inventory | `adjustment_id`, `value_amount?`, `currency?` | (approval request created synchronously; event for notifications) |
| `inventory.reconciliation_mismatch` | inventory | `run_id`, `mismatch_count` | notifications (tenant admin), ops alert |
| `inventory.stockout_risk_detected` | inventory (scheduled replenishment run) | `warehouse_id`, `product_ids[]`, `horizon_days` | notifications, dashboard |
| `requisition.submitted` / `.approved` / `.rejected` / `.cancelled` | procurement | `requisition_number`, `requester_id`, `status` | notifications, analytics |
| `rfq.issued` / `.closed` / `.awarded` / `.withdrawn` | procurement | `rfq_number`, `supplier_ids[]` (issued), `status` | notifications (portal invitations), analytics |
| `rfq.supplier_invited` | procurement | `rfq_id`, `supplier_id`, `rfq_supplier_id` | notifications (portal/email) |
| `quotation.submitted` | procurement | `rfq_id`, `supplier_id`, `revision_no`, `source` | notifications (buyer), analytics |
| `po.submitted` / `.approved` / `.rejected` / `.revised` / `.sent` / `.acknowledged` / `.received` / `.closed` / `.cancelled` | procurement | `po_number`, `revision_no`, `supplier_id`, `status`, `total_amount`, `currency` | notifications, integrations (outbound PO on `po.sent` / `po.revised`), analytics, portal |
| `receipt.posted` / `receipt.reversed` | procurement | `receipt_id`, `purchase_order_id`, `movement_id` | integrations (outbound receipts), analytics, notifications (buyer on discrepancy) |
| `approval.requested` | approvals | `request_id`, `resource_type`, `resource_id`, `step_no`, `eligible_user_ids[]` | notifications |
| `approval.decided` | approvals | `request_id`, `step_no`, `decision`, `final_status?` | notifications, analytics. (The resource's state change is done synchronously by the approvals service calling the owning module in the same transaction, not via this event.) |
| `approval.blocked` / `approval.invalidated` | approvals | `request_id`, `reason_code` | notifications (admin / requester) |
| `document.uploaded` / `document.scan_completed` / `document.needs_review` / `document.committed` / `document.rejected` | documents | `document_id`, `doc_type`, `status`, `linked_resource?` | notifications (reviewers), analytics (exception counts) |
| `connector.status_changed` | integrations | `integration_id`, `from`, `to`, `reason_code?` | notifications (admin), ops alert |
| `sync.job_completed` | integrations | `job_id`, `kind`, `entity`, `counts` | notifications on failures, analytics |
| `ai.tool_executed` | ai_tools | `agent_run_id`, `tool_code`, `outcome`, `reason_codes[]` | analytics (AI metrics), security monitoring |
| `ai.run_completed` | ai_tools | `agent_run_id`, `agent_code`, `status`, `tool_call_count` | analytics |

## 6. What is **not** an event

- Ledger + balance updates (same transaction, one module).
- Receipt posting → inventory movement (synchronous call, same transaction).
- Approval final decision → resource status change (synchronous, same transaction).
- Policy checks, authorization, audit writes.
- Anything a user waits for on screen.

## 7. Temporal signals vs events

Workflows are started/signalled by the API synchronously after commit (with a retry-safe deterministic workflow id), or by an event consumer when the trigger is itself an event. Example: `rfq.issued` → API starts `rfq:{id}` workflow directly in the command handler after commit; if that call fails, a consumer of `rfq.issued` starts it (idempotent by workflow id). Both paths converge because workflow ids are deterministic.

## 8. Testing requirements

- Producer tests assert the exact outbox row (type, version, minimal payload, no sensitive fields) for every command that emits.
- Consumer tests: duplicate delivery is a no-op; stale `aggregate.version` is ignored; unsupported schema version dead-letters; tenant mismatch between envelope and loaded aggregate is rejected and alerted.
- Contract test: every event in this catalogue has a JSON Schema and at least one producer fixture validating against it.
