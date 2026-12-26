import io
import json
from pathlib import Path

from PIL import Image

from app.schemas import BlueprintData


def _apply_bbox_cover(image: Image.Image, w: int, h: int) -> Image.Image:
    src = image.convert("RGBA")
    ratio = max(w / src.width, h / src.height)
    nw = max(int(src.width * ratio), 1)
    nh = max(int(src.height * ratio), 1)
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max((nw - w) // 2, 0)
    top = max((nh - h) // 2, 0)
    return resized.crop((left, top, left + w, top + h))


def render_template(blueprint_file: Path, images_dict: dict[str, bytes]) -> bytes:
    blueprint_data = json.loads(blueprint_file.read_text(encoding="utf-8"))
    blueprint = BlueprintData.model_validate(blueprint_data)
    canvas = Image.new("RGBA", (blueprint.canvas.width, blueprint.canvas.height), (0, 0, 0, 0))

    slots = sorted(blueprint.slots, key=lambda s: s.z_index)
    for slot in slots:
        raw = images_dict.get(slot.slot_name)
        if not raw:
            continue
        image = Image.open(io.BytesIO(raw))
        fitted = _apply_bbox_cover(image, slot.bbox.w, slot.bbox.h)

        # Mask-aware compositing hook; vector/raster can be expanded here without changing blueprint contract.
        canvas.alpha_composite(fitted, (slot.bbox.x, slot.bbox.y))

    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()
