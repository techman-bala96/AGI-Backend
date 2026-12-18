"""Thread-safe FIFO render queue & RAM-aware concurrency guard for Video Studio."""
from __future__ import annotations

import os
import threading
from typing import Any, Callable


def _detect_total_ram_gb() -> float:
    """Read total system RAM in GiB from /proc/meminfo (defaults to 8.0 if unavailable)."""
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb / (1024.0 * 1024.0)
    except Exception:
        pass
    return 8.0


def get_max_concurrent_renders() -> int:
    """Configured max concurrent renders (VIDEO_MAX_CONCURRENT_RENDERS, or 1 if <8GB RAM else 2)."""
    raw = os.getenv("VIDEO_MAX_CONCURRENT_RENDERS")
    if raw is not None and raw.strip():
        try:
            return max(1, int(raw.strip()))
        except ValueError:
            pass
    return 1 if _detect_total_ram_gb() < 8.0 else 2


def get_ffmpeg_threads(export_quality: str = "720p") -> int:
    """Bounded FFmpeg thread count to avoid CPU/RAM spikes during concurrent renders."""
    raw = os.getenv("VIDEO_FFMPEG_THREADS")
    if raw is not None and raw.strip():
        try:
            return max(1, int(raw.strip()))
        except ValueError:
            pass
    return 2 if str(export_quality).strip().lower() == "1080p" else 4


class VideoRenderQueue:
    """FIFO in-process render queue with bounded concurrency and live queue_position reporting."""

    def __init__(self, max_concurrent: int | None = None) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._max_concurrent = max(1, int(max_concurrent)) if max_concurrent is not None else get_max_concurrent_renders()
        self._active: list[str] = []
        self._waiting: list[str] = []
        self._callbacks: dict[str, Callable[[int], None]] = {}

    @property
    def max_concurrent(self) -> int:
        with self._lock:
            return self._max_concurrent

    def set_max_concurrent(self, limit: int) -> None:
        with self._cond:
            self._max_concurrent = max(1, int(limit))
            self._cond.notify_all()

    def status_for(self, project_id: str) -> dict[str, int]:
        with self._lock:
            if project_id in self._waiting:
                pos = self._waiting.index(project_id) + 1
            else:
                pos = 0
            return {
                "queue_position": pos,
                "active_renders": len(self._active),
                "queued_renders": len(self._waiting),
                "max_concurrent_renders": self._max_concurrent,
            }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active_renders": len(self._active),
                "queued_renders": len(self._waiting),
                "max_concurrent_renders": self._max_concurrent,
                "active_project_ids": list(self._active),
                "queued_project_ids": list(self._waiting),
            }

    def _notify_positions_locked(self) -> None:
        for idx, pid in enumerate(self._waiting):
            cb = self._callbacks.get(pid)
            if cb:
                try:
                    cb(idx + 1)
                except Exception:
                    pass

    def enqueue(
        self,
        project_id: str,
        job_fn: Callable[[], None],
        on_queued: Callable[[int], None] | None = None,
    ) -> dict[str, int]:
        """Queue a render job; runs immediately if a concurrency slot is free, else waits FIFO."""
        with self._cond:
            if project_id in self._active:
                return {
                    "queue_position": 0,
                    "active_renders": len(self._active),
                    "queued_renders": len(self._waiting),
                    "max_concurrent_renders": self._max_concurrent,
                }
            if project_id in self._waiting:
                pos = self._waiting.index(project_id) + 1
                return {
                    "queue_position": pos,
                    "active_renders": len(self._active),
                    "queued_renders": len(self._waiting),
                    "max_concurrent_renders": self._max_concurrent,
                }

            self._waiting.append(project_id)
            if on_queued:
                self._callbacks[project_id] = on_queued
            immediate = len(self._active) < self._max_concurrent and self._waiting[0] == project_id
            initial_pos = 0 if immediate else len(self._waiting)
            if initial_pos > 0 and on_queued:
                try:
                    on_queued(initial_pos)
                except Exception:
                    pass

            result = {
                "queue_position": initial_pos,
                "active_renders": len(self._active),
                "queued_renders": len(self._waiting),
                "max_concurrent_renders": self._max_concurrent,
            }

        def _worker() -> None:
            with self._cond:
                while (
                    project_id not in self._waiting
                    or self._waiting[0] != project_id
                    or len(self._active) >= self._max_concurrent
                ):
                    if project_id not in self._waiting:
                        return
                    self._cond.wait()
                self._waiting.pop(0)
                self._callbacks.pop(project_id, None)
                self._active.append(project_id)
                self._notify_positions_locked()
            try:
                job_fn()
            finally:
                with self._cond:
                    if project_id in self._active:
                        self._active.remove(project_id)
                    self._cond.notify_all()

        threading.Thread(target=_worker, name=f"vs-render-{project_id}", daemon=True).start()
        return result


render_queue = VideoRenderQueue()
