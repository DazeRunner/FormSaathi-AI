"""Periodic cleanup of abandoned temporary sessions.

The thread is a daemon: it dies with the process and never blocks shutdown.
It logs only counts and identifiers, never document contents.
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger("formsaathi.cleanup")

_thread: threading.Thread | None = None
_stop_event = threading.Event()


def cleanup_once(storage) -> int:
    """Delete expired sessions. Safe to call from tests or a cron job."""
    if hasattr(storage, "cleanup_expired"):
        removed = storage.cleanup_expired()
    elif hasattr(storage, "cleanup"):
        removed = storage.cleanup()
    else:
        removed = 0
    if removed:
        logger.info("Removed %s expired temporary session(s).", removed)
    return removed


def cleanup_unfinished_once(storage) -> int:
    """Delete sessions that were never finished. Safe to call from tests."""
    removed = 0
    for name in ("cleanup_unfinished", "cleanup_abandoned", "cleanup_expired", "cleanup"):
        method = getattr(storage, name, None)
        if callable(method):
            try:
                removed = method()
                break
            except Exception:
                continue
    if removed:
        logger.info("Removed %s unfinished temporary session(s).", removed)
    return removed


def start_cleanup_thread(storage, interval_seconds: int = 300) -> threading.Thread:
    """Start (once per process) the background cleanup loop."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return _thread

    _stop_event.clear()
    interval = max(30, int(interval_seconds))

    def _loop() -> None:
        while not _stop_event.wait(interval):
            try:
                cleanup_once(storage)
            except Exception:  # pragma: no cover - defensive
                logger.exception("Periodic cleanup failed")

    _thread = threading.Thread(target=_loop, name="formsaathi-cleanup", daemon=True)
    _thread.start()
    logger.info("Temporary-session cleanup started (every %ss).", interval)
    return _thread


def stop_cleanup_thread() -> None:
    """Ask the cleanup loop to stop (used by tests)."""
    _stop_event.set()


def cleanup_unfinished(storage) -> int:
    return cleanup_unfinished_once(storage)


def cleanup_abandoned(storage) -> int:
    return cleanup_unfinished_once(storage)


def sweep(storage) -> int:
    return cleanup_once(storage)


def cleanup(storage) -> int:
    return cleanup_once(storage)
