"""Measure proxy, hash, and treatment throughput on this machine.

Prints JSON only. Numbers in that JSON are the measurement. Nothing here is a target.
"""
from __future__ import annotations

import io
import json
import sys
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image

from app.services.derivatives import DerivativeCache, make_proxy
from app.services.render_engine import apply_ops
from app.services.treatment import treatment_to_ops


def _jpeg(width: int, height: int, seed: int) -> bytes:
    image = Image.new("RGB", (width, height), ((seed * 17) % 255, (seed * 29) % 255, (seed * 13) % 255))
    image.putpixel((0, 0), (seed & 255, (seed >> 8) & 255, (seed >> 16) & 255))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _run(count: int, width: int, height: int, cache: DerivativeCache) -> dict:
    tracemalloc.start()
    payloads = [_jpeg(width, height, index) for index in range(count)]
    started = time.perf_counter()
    hits = 0
    for payload in payloads:
        _digest, _proxy, hit = cache.proxy_for(payload)
        hits += int(hit)
    elapsed = time.perf_counter() - started
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "photos": count,
        "pixels": f"{width}x{height}",
        "seconds": round(elapsed, 4),
        "photos_per_second": round(count / elapsed, 2) if elapsed else None,
        "cache_hits": hits,
        "peak_memory_mib": round(peak / (1024 * 1024), 2),
    }


def main() -> None:
    ops, problems = treatment_to_ops(["sepia", "vignette"])
    sample = Image.open(io.BytesIO(_jpeg(1600, 1200, 1)))
    apply_ops(sample, ops, target="preview")
    started = time.perf_counter()
    apply_ops(sample, ops, target="preview")
    preview_seconds = time.perf_counter() - started
    started = time.perf_counter()
    apply_ops(sample, ops, target="full")
    full_seconds = time.perf_counter() - started

    rawpy_available = False
    try:
        import rawpy  # noqa: F401

        rawpy_available = True
    except Exception:
        rawpy_available = False

    payloads = [_jpeg(640, 480, index) for index in range(32)]
    started = time.perf_counter()
    for payload in payloads:
        make_proxy(payload)
    serial = time.perf_counter() - started
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(make_proxy, payloads))
    parallel = time.perf_counter() - started

    report = {
        "proxy_and_hash": {
            "n100_640x480": _run(100, 640, 480, DerivativeCache(ROOT / "storage" / "benchmark-cache" / "n100")),
            "n500_640x480": _run(500, 640, 480, DerivativeCache(ROOT / "storage" / "benchmark-cache" / "n500")),
            "n20_2400x1600": _run(20, 2400, 1600, DerivativeCache(ROOT / "storage" / "benchmark-cache" / "n20")),
        },
        "treatment_1600x1200": {
            "preview_seconds": round(preview_seconds, 4),
            "full_seconds": round(full_seconds, 4),
            "problems": problems,
        },
        "proxy_32_of_640x480": {
            "serial_seconds": round(serial, 4),
            "workers_4_seconds": round(parallel, 4),
        },
        "rawpy_installed": rawpy_available,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
