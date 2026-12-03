"""Spread plan and photo placement for albums built from the spread library.

The library engine lives in the template service checkout, which uses the same package name as
this service, so it is run as a child process. Placement follows the engine's head and shoulder
rules: a window is filled only when nobody is cut, otherwise the spread goes to manual review."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from .psd_ingest import atu_backend_path

_RUNNER = r"""
import json, sys, os
atu = sys.argv[1]
sys.path.insert(0, atu); os.chdir(atu)
cfg = json.load(sys.stdin)
from app.template_library import album_engine as E
ev, look, ori, size = cfg["event"], cfg["look"], cfg["orientation"], cfg["size"]
registry = {r["file"]: r for r in E.registry()}
rows = []
for up in cfg["files"]:
    row = registry.get(up["filename"])
    if row is not None:
        if ev in E.home_events(row) and E._look_ok(row, look) and not E._wrong_dress(row, ev):
            row = dict(row); row["upload_id"] = up["id"]; rows.append(row)
        continue
    faces = up.get("faces") or []
    heads = [[f[0], f[1], f[2], f[3], max(0.0, f[1] - f[3] * 0.45), 0, 1] for f in faces]
    rows.append({"file": up["filename"], "upload_id": up["id"], "kind": "people" if faces else "detail",
        "width": up["width"], "height": up["height"], "faces": faces, "heads": heads, "roles": [],
        "events": [ev], "chapters": {}, "looks": [look], "hard": False, "problems": [], "content_box": None})
E.pool = lambda event, look_: tuple(rows)
cell = E.fill_cell(ev, look, ori, size)
best = (0, {p.spread.index: (p.spread, p.placed, p.review) for p in cell.pages})
spreads = [cell.pages[i - 1].spread for i in cfg["order"]]
by_file = {r["file"]: r for r in rows}
out = []
for ix in cfg["order"]:
    sp, placed, review = best[1][ix] if ix in best[1] else (None, None, "no layout")
    entry = {"index": ix, "review": review, "slots": []}
    for slot, pl in zip(sp.slots, placed):
        item = {"slot_name": slot.slot_name, "rect": [slot.x, slot.y, slot.w, slot.h], "chapter": slot.chapter,
                "shot_type": slot.shot_type, "roles": list(slot.required_roles), "requirement": slot.requirement}
        if pl is not None:
            r = by_file[pl.file]
            item.update({"upload_id": r["upload_id"], "file": pl.file, "crop": list(pl.crop),
                         "width": r["width"], "height": r["height"], "upscale": pl.upscale})
        entry["slots"].append(item)
    out.append(entry)
print("RESULT" + json.dumps({"pages": out, "width": spreads[0].width, "height": spreads[0].height}))
"""


def library_cell(atu_template: dict) -> dict | None:
    folder = str(atu_template.get("folder_path") or "")
    m = re.match(r"templates/spreads/([^/]+)/([^/]+)/([^/]+)/([^/]+)", folder)
    if not m:
        return None
    return {"event": m.group(1), "look": m.group(2), "orientation": m.group(3), "size": m.group(4)}


def library_index(atu_template: dict) -> int | None:
    key = str(atu_template.get("library_key") or "")
    m = re.search(r"(\d+)(?:\.psd)?$", key)
    return int(m.group(1)) if m else None


def spread_order(selected: int | None, available: list[int], count: int) -> list[int]:
    """The chosen spread first, then the rest of the library cell in order."""
    ordered = sorted(available)
    if selected in ordered:
        ordered.remove(selected)
        ordered.insert(0, selected)
    if not ordered:
        return []
    return [ordered[i % len(ordered)] for i in range(count)] if count > len(ordered) else ordered[:count]


def run_engine_fill(cell: dict, order: list[int], files: list[dict]) -> dict:
    root = atu_backend_path()
    if root is None:
        raise RuntimeError("The spread library is not available on this server.")
    payload = dict(cell, order=order, files=files)
    proc = subprocess.run(
        [sys.executable, "-c", _RUNNER, str(root)],
        input=json.dumps(payload), capture_output=True, text=True, timeout=600,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT"):
            return json.loads(line[6:])
    raise RuntimeError("Spread placement failed: " + (proc.stderr or "no output")[-400:])
