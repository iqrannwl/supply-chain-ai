"""Entry point for the workflow-worker process.

Temporal workflows and activities are registered in later prompts
(RFQ lifecycle, sync, reconciliation).
Until then the process validates its settings, serves health probes and waits for shutdown.
"""

import logging

from scai.shared.config import WorkerSettings
from scai.shared.health_server import start_health_server
from scai.shared.logging import configure_logging
from scai.shared.process import wait_for_shutdown

SERVICE = "workflow-worker"
logger = logging.getLogger(__name__)


class Settings(WorkerSettings):
    health_port: int = 8091


def main() -> None:
    settings = Settings()
    configure_logging(SERVICE, settings.log_level, settings.log_format)
    server = start_health_server(settings.health_host, settings.health_port, SERVICE)
    logger.info("%s started (health on %s:%s)", SERVICE, settings.health_host, settings.health_port)
    try:
        wait_for_shutdown()
    finally:
        server.shutdown()
        logger.info("%s stopped", SERVICE)


if __name__ == "__main__":
    main()
