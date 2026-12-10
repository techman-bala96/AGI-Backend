"""Build the sample-photo previews of the real 15x28 PSD sheets.

Each sheet is filled with real wedding sample photos by the same engine auto-fill
uses (face and body safe cover crops, see app/services/real_fill.py), drawn into the
PSD artwork through each photo area's visible outline, with the PSD's own text that
sits above the photos (overlay-<key>.png) drawn on top.

    python scripts/build_real_previews.py --samples DIR [--detections cache.json]

Writes app/static/drive/filled-<key>.jpg and app/static/drive/sample_fills.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.real_fill import Frame, Photo, assign, crop_region, detail_profile, detect, DETAIL_VERSION  # noqa: E402

DRIVE = ROOT / "app" / "static" / "drive"
KEYS = ["15x28-1_1", "15x28-1_5", "15x28-1_6", "15x28-1_9", "15x28-1_10"]
OUT_W = 1800


def load_photos(folder: Path, cache_path: Path | None) -> list[Photo]:
    import cv2

    cache = json.loads(cache_path.read_text()) if cache_path and cache_path.is_file() else {}
    photos = []
    for path in sorted(folder.glob("*.jpg")):
        found = cache.get(path.name)
        if found and (found.get("detail") or {}).get("v") != DETAIL_VERSION:
            found["detail"] = detail_profile(cv2.imread(str(path)))
        if not found:
            img = cv2.imread(str(path))
            found = detect(img)
            found["width"], found["height"] = img.shape[1], img.shape[0]
            cache[path.name] = found
        photos.append(
            Photo(
                id=path.name,
                name=path.name,
                width=found["width"],
                height=found["height"],
                faces=[tuple(f) for f in found["faces"]],
                people=[tuple(p) for p in found["people"]],
                detail=found.get("detail"),
            )
        )
    if cache_path:
        cache_path.write_text(json.dumps(cache, indent=1))
    return photos


def build(folder: Path, cache: Path | None) -> dict:
    data = json.loads((DRIVE / "real_psd_slots.json").read_text())
    photos = load_photos(folder, cache)
    fills: dict[str, dict] = {}
    heroes: set[str] = set()
    for key in KEYS:
        sheet = data[key]
        W, H = sheet["canvas"]["width"], sheet["canvas"]["height"]
        frames = []
        for s in sheet["slots"]:
            b, m = s["bbox_norm"], s["mask"]
            frames.append(Frame(id=s["slot_id"], aspect=(b["w"] * W) / (b["h"] * H), area=b["w"] * b["h"], mask=None if m["kind"] == "rect" else m["points"]))
        placed = assign(frames, photos, used=heroes)  # every card opens on a different hero photo
        hero = max(frames, key=lambda f: f.area).id
        if hero in placed:
            heroes.add(placed[hero][0].id)
        k = OUT_W / W
        page = Image.open(DRIVE / f"design-{key}.png").convert("RGB").resize((OUT_W, round(H * k)), Image.LANCZOS)
        sheet_fills = {}
        for s in sorted(sheet["slots"], key=lambda s: s["z_index"]):
            if s["slot_id"] not in placed:
                continue
            photo, fit = placed[s["slot_id"]]
            b = s["bbox_norm"]
            bx, by = round(b["x"] * W * k), round(b["y"] * H * k)
            bw, bh = max(1, round(b["w"] * W * k)), max(1, round(b["h"] * H * k))
            x, y, w, h = fit.crop
            with Image.open(folder / photo.name) as im:
                piece = im.convert("RGB").crop((round(x), round(y), round(x + w), round(y + h))).resize((bw, bh), Image.LANCZOS)
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).polygon([(u * bw, v * bh) for u, v in s["mask"]["points"]], fill=255)
            page.paste(piece, (bx, by), mask)
            sheet_fills[s["slot_id"]] = {
                "photo": Path(photo.name).stem,
                "crop": crop_region(photo, fit.crop),
                "people": len(photo.faces),
                "full_body": fit.full_body,
            }
        overlay = DRIVE / f"overlay-{key}.png"
        if overlay.is_file():
            ov = Image.open(overlay).convert("RGBA").resize(page.size, Image.LANCZOS)
            page = page.convert("RGBA")
            page.alpha_composite(ov)
            page = page.convert("RGB")
        page.save(DRIVE / f"filled-{key}.jpg", quality=86, optimize=True, progressive=True)
        fills[key] = sheet_fills
        print(key, f"{len(sheet_fills)}/{len(sheet['slots'])}", flush=True)
    (DRIVE / "sample_fills.json").write_text(json.dumps(fills, indent=2) + "\n")
    return fills


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", required=True, type=Path)
    ap.add_argument("--detections", type=Path)
    args = ap.parse_args()
    build(args.samples, args.detections)


if __name__ == "__main__":
    main()
