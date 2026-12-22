#!/bin/sh
# One-shot MinIO setup (idempotent): private versioned buckets and a least-privilege app user
# limited to those buckets (ADR-0007). The root user is for administration only.
set -eu

: "${MINIO_ROOT_USER:?missing}" "${MINIO_ROOT_PASSWORD:?missing}"
: "${SCAI_S3_ACCESS_KEY_ID:?missing}" "${SCAI_S3_SECRET_ACCESS_KEY:?missing}"
export MC_CONFIG_DIR=/tmp/mc

mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null

for bucket in scai-documents scai-exports; do
  mc mb --ignore-existing "local/$bucket"
  mc anonymous set none "local/$bucket" >/dev/null
  mc version enable "local/$bucket"
done

mc admin policy create local scai-app /setup/app-policy.json
mc admin user add local "$SCAI_S3_ACCESS_KEY_ID" "$SCAI_S3_SECRET_ACCESS_KEY"
# Attaching an already-attached policy is a no-op (exit 0), so this stays idempotent.
mc admin policy attach local scai-app --user "$SCAI_S3_ACCESS_KEY_ID" >/dev/null

echo "minio buckets and app user ready"
