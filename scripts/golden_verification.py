"""Golden verification v2: dynamic fill, no file-name shortcuts, no images written.

Slots come from the app's own template set (set 2) blueprints: visible shape masks from
slot_shape.slot_masks, layer info (placing | rule | edit) from the blueprint. Photos are the
golden input photos with only what analysis gives (size, face boxes); the file name is
used ONLY to compare with the golden answer, never to choose. No people are registered
(the golden data has none), so series cannot come from people here.

Writes report-v2.md and result-v2.json in this folder.
"""
import asyncio, json, sys
from pathlib import Path
from PIL import Image, ImageDraw

sys.path.insert(0, "/workspace/slotinfo-app/wt/AGI-Backend")
import asyncpg
from app.services.fill_assign import PhotoIn, SlotIn, assign, cover_crop, crop_containing, mask_safe_crop, protected_box
from app.services.layer_info_fill import apply_layer_info, photo_kind_for, photo_series, effective_info
from app.services.slot_shape import slot_masks
from app.services.slot_split import normalize_blueprint
from app.services.slot_visibility import cached_visible_paths
from app.services.template_set_service import frames_from_blueprint

G = Path("/workspace/agi-golden-dataset")
OUT = Path(__import__("os").environ.get("AGI_GOLDEN_OUT", "/workspace/slotinfo-app/golden-fill"))
m = json.loads((G / "manifest.json").read_text())
faces, paths, golden_by_key = {}, {}, {}
for sh in m["sheets"]:
    for sl in sh["slots"]:
        faces.setdefault(sl["source_photo"], [tuple(b) for b in (sl.get("faces_px") or [])])
        golden_by_key[(sh["sheet"], sl["slot_id"])] = sl
for p in sorted((G / "inputs/slot_images").glob("sheet-*/*.jpg")):
    paths.setdefault(p.name.split("_", 1)[1], p)
names = sorted(paths)
anon = {nm: f"p{i:02d}" for i, nm in enumerate(names)}  # the engine only sees these ids


async def files():
    c = await asyncpg.connect("postgresql://agi_slotinfo:agi_slotinfo_local@127.0.0.1:5432/agi_slotinfo")
    rows = await c.fetch("select filename, psd_path, blueprint from template_set_files where set_id=2 and status='accepted' order by sort_order")
    await c.close()
    return rows


SIM = False  # mode B: simulate the user's registrations / tags


def simulated_tags(nm):
    """Mode B only: what perfect face matching and object/place tagging would give,
    taken from the photo name. Shows the ceiling when people and places are registered."""
    low = nm.lower()
    roles = set()
    if "bride" in low or "couple" in low: roles.add("bride")
    if "groom" in low or "couple" in low: roles.add("groom")
    if "family" in low: roles.add("mother")
    if "candid" in low or "friend" in low: roles.add("friend")
    places = [w for w in ("thaali", "saptapadi", "kanya", "ritual", "mandap", "venue") if w in low]
    return roles, places


def photo(nm):
    w, h = Image.open(paths[nm]).size
    boxes = faces.get(nm, [])
    roles, places = simulated_tags(nm) if SIM else (set(), [])
    series = photo_series(roles, places, [], len(boxes))
    return PhotoIn(id=anon[nm], face_boxes=boxes, width=w, height=h, quality=0.5,
                   shot_type=photo_kind_for(series, len(boxes)), series=series, words=set())


def raster(points, parts=None, n=200):
    im = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(im)
    for poly in ([p["points"] for p in parts] if parts else [points]):
        d.polygon([(x * n, y * n) for x, y in poly], fill=1)
    return im


def iou_masks(a, b):
    A, B = a.tobytes(), b.tobytes()
    inter = sum(1 for x, y in zip(A, B) if x and y)
    union = sum(1 for x, y in zip(A, B) if x or y)
    return inter / union if union else 1.0


def iou_box(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx)); iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter)


def match_golden(gsheet, bslot):
    """Golden slot for an app slot: the manifest id when present, else the best box overlap."""
    if bslot.get("manifest_slot_id"):
        return bslot["manifest_slot_id"]
    b = bslot.get("bbox") or {}
    box = (b.get("x", 0), b.get("y", 0), b.get("w", 1), b.get("h", 1))
    best = max(gsheet["slots"], key=lambda g: iou_box(box, (g["bbox_px"]["x"], g["bbox_px"]["y"], g["bbox_px"]["w"], g["bbox_px"]["h"])))
    return best["slot_id"]


def old_crop(ph, aspect, mask):
    pts = (mask or {}).get("points"); parts = (mask or {}).get("parts")
    if (pts or parts) and ph.face_boxes:
        return mask_safe_crop(ph.width, ph.height, ph.face_boxes, aspect, pts or [[0, 0], [1, 0], [1, 1], [0, 1]], parts)
    box = protected_box(ph.width, ph.height, ph.face_boxes) if ph.face_boxes else None
    return crop_containing(ph.width, ph.height, box, aspect) if box else None


def main():
    rows = asyncio.run(files())
    sheets = []
    for idx, r in enumerate(rows):
        bp = r["blueprint"] if isinstance(r["blueprint"], dict) else json.loads(r["blueprint"])
        bp, _ = normalize_blueprint(r["psd_path"], bp, r["filename"])
        masks = slot_masks(bp, cached_visible_paths(r["psd_path"], bp))
        frames = frames_from_blueprint(bp, masks)
        sheets.append((idx + 1, bp, frames))
    out_rows, mask_rows, crop_rows = [], [], []
    for pool in ("sheet", "all"):
        for n, bp, frames in sheets:
            gsheet = next(s for s in m["sheets"] if s["sheet"] == n)
            canvas = bp.get("canvas") or {}
            cw, ch = float(canvas.get("width") or 8400), float(canvas.get("height") or 4500)
            slots = []
            for i, fr in enumerate(frames):
                ins = fr["instructions"]
                aspect = (fr["w_pct"] * cw) / max(1e-6, fr["h_pct"] * ch)
                base = SlotIn(id=fr["slot_id"], aspect=aspect, order=i, mask=ins.get("mask") or {"kind": "rect", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]})
                slots.append(apply_layer_info(base, effective_info(ins), by_role={}))
            bpslot = {s["slot_name"]: s for s in bp["slots"]}
            pool_names = sorted({p.name.split("_", 1)[1] for p in (G / f"inputs/slot_images/sheet-{n}").glob("*.jpg")}) if pool == "sheet" else names
            photos = {anon[nm]: photo(nm) for nm in pool_names}
            back = {anon[nm]: nm for nm in pool_names}
            placed = assign(slots, list(photos.values()))
            for pl, s, fr in zip(sorted(placed, key=lambda p: [x.id for x in slots].index(p.slot_id)), slots, frames):
                gid = match_golden(gsheet, bpslot[fr["slot_id"]])
                g = golden_by_key.get((n, gid))
                ours = back.get(pl.photo_id) if pl.photo_id else None
                row = dict(pool=pool, sheet=n, slot=fr["slot_id"], golden_slot=gid, ours=ours, golden=g["source_photo"] if g else None,
                           same=bool(g) and ours == g["source_photo"], match=pl.match, warning=pl.warning)
                out_rows.append(row)
                if pool == "sheet" and g:
                    # mask vs golden visible polygon
                    gm = g["mask"]["points_norm_in_slot_bbox"]
                    om = fr["instructions"].get("mask")
                    ours_r = raster(om["points"], om.get("parts")) if om else raster([[0, 0], [1, 0], [1, 1], [0, 1]])
                    mask_rows.append(dict(sheet=n, slot=fr["slot_id"], golden_kind=g["mask"]["kind"], ours_kind="polygon" if om else "rect",
                                          iou=round(iou_masks(ours_r, raster(gm)), 3)))
                    # crop of the golden photo in this slot: old tight vs new cover, vs golden crop
                    gp = photo(g["source_photo"])
                    gc = tuple(g["crop"]["crop_px"])
                    new = cover_crop(gp.width, gp.height, gp.face_boxes, s.aspect, (om or {}).get("points"), (om or {}).get("parts"))
                    old = old_crop(gp, s.aspect, om)
                    crop_rows.append(dict(sheet=n, slot=fr["slot_id"], faces=len(gp.face_boxes),
                                          golden_area=round(gc[2] * gc[3] / (gp.width * gp.height), 3),
                                          old_area=round(old[2] * old[3] / (gp.width * gp.height), 3) if old else None,
                                          new_area=round(new[2] * new[3] / (gp.width * gp.height), 3) if new else None,
                                          old_iou=round(iou_box(old, gc), 3) if old else None,
                                          new_iou=round(iou_box(new, gc), 3) if new else None))
    (OUT / "result-v2.json").write_text(json.dumps(dict(fill=out_rows, masks=mask_rows, crops=crop_rows), indent=1))
    return out_rows, mask_rows, crop_rows


def avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


if __name__ == "__main__":
    SIM = True
    fill_b, _, _ = main()
    SIM = False
    fill, masks, crops = main()
    L = ["# Golden verification v2 (dynamic fill, no file-name shortcuts)", "",
         "Script: run_golden_fill_v2.py. Raw rows: result-v2.json. No images written.",
         "Engine input: slot visible shapes + layer info from the app's set 2 blueprints; photos carry only size and detected face boxes.", "",
         "## Fill (Mode A: nothing registered, nothing tagged; the engine never sees file names)"]
    for pool in ("sheet", "all"):
        rs = [r for r in fill if r["pool"] == pool]
        L.append(f"- Pool '{pool}': same photo as golden {sum(r['same'] for r in rs)}/{len(rs)}; empty {sum(1 for r in rs if not r['ours'])}; exact {sum(r['match']=='exact' for r in rs)}, partial {sum(r['match']=='partial' for r in rs)}")
    L += ["", "## Fill (Mode B: people and objects/places registered and tagged; tags simulated from the photo names as perfect matching)"]
    for pool in ("sheet", "all"):
        rs = [r for r in fill_b if r["pool"] == pool]
        L.append(f"- Pool '{pool}': same photo as golden {sum(r['same'] for r in rs)}/{len(rs)}; empty {sum(1 for r in rs if not r['ours'])}; exact {sum(r['match']=='exact' for r in rs)}, partial {sum(r['match']=='partial' for r in rs)}")
    poly = [r for r in masks if r["golden_kind"] == "polygon"]
    L += ["", "## Shapes", f"- Slots clipped to a visible shape (not the box): {sum(r['ours_kind']=='polygon' for r in masks)}/{len(masks)}; golden polygon slots {len(poly)}",
          f"- Mask IoU vs golden visible polygon: all {avg([r['iou'] for r in masks])}, polygon slots {avg([r['iou'] for r in poly])}, min {min(r['iou'] for r in masks)}",
          "", "## Crop (golden photo in its golden slot)",
          f"- Crop area as share of photo: golden {avg([r['golden_area'] for r in crops])}, old tight {avg([r['old_area'] for r in crops])}, new cover {avg([r['new_area'] for r in crops])}",
          f"- IoU with the golden crop: old tight {avg([r['old_iou'] for r in crops])}, new cover {avg([r['new_iou'] for r in crops])}",
          f"- New crop found for {sum(1 for r in crops if r['new_area'])}/{len(crops)} slots (rest fall back to the mask-safe crop)", ""]
    L += ["## Per slot (pool 'sheet')", "| sheet | slot | ours | golden | same | match | mask IoU | crop IoU old -> new |", "|---|---|---|---|---|---|---|---|"]
    mk = {(r["sheet"], r["slot"]): r for r in masks}; ck = {(r["sheet"], r["slot"]): r for r in crops}
    for r in [r for r in fill if r["pool"] == "sheet"]:
        k = (r["sheet"], r["slot"])
        L.append(f"| {r['sheet']} | {r['slot']} | {r['ours']} | {r['golden']} | {'yes' if r['same'] else 'no'} | {r['match']} | {mk.get(k, {}).get('iou')} | {ck.get(k, {}).get('old_iou')} -> {ck.get(k, {}).get('new_iou')} |")
    (OUT / "report-v2.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:24]))
