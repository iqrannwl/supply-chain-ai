#!/usr/bin/env bash
# deploy.sh <staging|production> <version>
#
# The provider-neutral release procedure. Each step below must be implemented for the chosen
# platform (AWS ECS Fargate is the documented default, Q-05 / ADR-0008) before the repository
# variable DEPLOY_ENABLED is set to true. Until then this script stops with an error rather than
# pretending to deploy.
#
# Procedure (keep this order; see docs/engineering/ci-cd.md "Release and rollback"):
#   1. Resolve each image tag to an immutable digest; deploy by digest only.
#   2. Run `scai-migrate upgrade head` as a one-off task with the api image, using the
#      migrator credentials from the secrets manager. Migrations must be backward compatible
#      with the version currently running (expand/contract), so the old version keeps working.
#   3. Roll out api, ai-engine, workflow-worker, document-worker, then web, with rolling
#      updates gated on /readyz (health) and automatic rollback of the service on failure.
#   4. Smoke test: GET /healthz and /readyz through the load balancer; fail the job if not 200.
#   5. Record the deployed version (digests, commit, time, approver) as a deployment record.
set -euo pipefail

environment="${1:?usage: deploy.sh <staging|production> <version>}"
version="${2:?usage: deploy.sh <staging|production> <version>}"

case "$environment" in
  staging | production) ;;
  *) echo "unknown environment: $environment" >&2; exit 2 ;;
esac

echo "::error::No deploy target is implemented yet (cloud provider decision Q-05 is open)." \
  "Refusing to deploy $version to $environment. Implement deployment/scripts/deploy.sh first."
exit 1
