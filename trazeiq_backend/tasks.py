"""Bounded in-process worker pool for best-effort side effects.

The deployment model is single-process (no Celery/Redis worker), but third
party calls (Pusher, Slack, webhooks, email) must not run on the request
path. ``defer`` queues work for a small set of daemon threads and hands the
request back immediately.

Work is best-effort: the queue is bounded so an outage cannot grow memory
without limit, and tasks are lost if the process exits. That is an accepted
trade-off for realtime/alert side effects, which are already best-effort.
"""

import logging
import queue
import threading

from django.conf import settings
from django.db import close_old_connections

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_queue: queue.Queue | None = None
_workers: list[threading.Thread] = []


def _worker() -> None:
    while True:
        fn, args, kwargs = _queue.get()
        try:
            close_old_connections()
            fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 — a bad side effect must not kill the worker
            logger.exception(
                "background side effect failed: %s",
                getattr(fn, "__qualname__", repr(fn)),
            )
        finally:
            close_old_connections()
            _queue.task_done()


def _ensure_started() -> queue.Queue:
    global _queue
    with _lock:
        if _queue is not None:
            return _queue
        queue_size = max(1, int(getattr(settings, "SIDE_EFFECT_QUEUE_SIZE", 1000)))
        worker_count = max(1, int(getattr(settings, "SIDE_EFFECT_WORKERS", 4)))
        _queue = queue.Queue(maxsize=queue_size)
        for index in range(worker_count):
            thread = threading.Thread(
                target=_worker,
                name=f"trazeiq-side-effect-{index}",
                daemon=True,
            )
            thread.start()
            _workers.append(thread)
        return _queue


def defer(fn, *args, **kwargs):
    """Run ``fn(*args, **kwargs)`` inline when sync mode is enabled, otherwise
    enqueue it. Returns the function result in sync mode, or whether the task
    was enqueued in async mode. Never blocks on a full queue."""
    if not getattr(settings, "SIDE_EFFECTS_ASYNC", True):
        return fn(*args, **kwargs)

    pending = _ensure_started()
    try:
        pending.put_nowait((fn, args, kwargs))
        return True
    except queue.Full:
        logger.warning(
            "side-effect queue full; dropping %s",
            getattr(fn, "__qualname__", repr(fn)),
        )
        return False


def wait_for_idle(timeout: float | None = None) -> bool:
    """Wait for queued work to finish. Intended for tests/shutdown paths."""
    pending = _queue
    if pending is None:
        return True
    if timeout is None:
        pending.join()
        return pending.unfinished_tasks == 0
    done = threading.Event()

    def _watcher() -> None:
        pending.join()
        done.set()

    threading.Thread(target=_watcher, daemon=True).start()
    return done.wait(timeout)
