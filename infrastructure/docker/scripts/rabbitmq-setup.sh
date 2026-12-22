#!/bin/sh
# One-shot RabbitMQ setup (idempotent): the `scai` vhost (created by RABBITMQ_DEFAULT_VHOST) and
# an application user that can only use that vhost. The admin user is for the management UI.
set -eu

: "${RABBITMQ_ADMIN_PASSWORD:?missing}" "${SCAI_RABBITMQ_APP_PASSWORD:?missing}"

admin() {
  rabbitmqadmin --non-interactive --host rabbitmq --port 15672 \
    --username scai_admin --password "$RABBITMQ_ADMIN_PASSWORD" "$@"
}

admin declare vhost --name scai
admin declare user --name scai_app --password "$SCAI_RABBITMQ_APP_PASSWORD" --tags ""
admin declare permissions --vhost scai --username scai_app \
  --configure '.*' --read '.*' --write '.*'

echo "rabbitmq vhost and app user ready"
