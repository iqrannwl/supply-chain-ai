# ADR-0007 — S3-compatible object storage

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Store uploaded documents, generated PDFs and exports in S3-compatible storage (MinIO locally, S3 in cloud). Private buckets only; keys `tenants/{tenant_id}/{area}/{uuid}`; versioning on; server-side encryption with KMS; downloads only via signed URLs (≤ 5 min) issued after an API authorization check; uploads go through the API (size/type checks) in MVP, direct signed uploads later if needed.

## Alternatives considered
Database BLOBs (bloats backups, slows DB) · filesystem volumes (not durable across containers).

## Consequences
Tenant exit uses prefix deletion (plus per-tenant data key for crypto-shredding — to confirm in Prompt 40).
