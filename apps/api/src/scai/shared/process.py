"""Helpers for long-running worker processes."""

import signal
import threading


def wait_for_shutdown() -> None:
    """Block until SIGTERM or SIGINT is received."""
    stop = threading.Event()

    def _handle(signum: int, _frame: object) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    stop.wait()
