"""Is the task queue reachable? A quick, cached check so requests never wait on it.

Without a running broker, Celery's send_task retries the connection for about
19 seconds before it gives up. Uploads used to pay that on every photo. The
check here answers in well under a millisecond once cached.
"""
from __future__ import annotations

import socket
import time
from urllib.parse import urlparse

_TTL = 10.0
_cache: dict[str, tuple[float, bool]] = {}


def _target() -> tuple[str, int]:
    try:
        from .config import settings

        url = urlparse(str(settings.REDIS_URL or ""))
        return url.hostname or "127.0.0.1", int(url.port or 6379)
    except Exception:
        return "127.0.0.1", 6379


def broker_up() -> bool:
    host, port = _target()
    key = f"{host}:{port}"
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and now - hit[0] < _TTL:
        return hit[1]
    try:
        sock = socket.create_connection((host, port), 0.3)
        sock.close()
        up = True
    except OSError:
        up = False
    _cache[key] = (now, up)
    return up


def send_task_if_up(name: str, args: list, queue: str | None = None) -> bool:
    """Queue a task when the broker is reachable. Returns False (and does nothing) otherwise."""
    if not broker_up():
        return False
    try:
        from ..worker import celery_app

        kwargs = {"args": args}
        if queue:
            kwargs["queue"] = queue
        celery_app.send_task(name, **kwargs)
        return True
    except Exception:
        return False
