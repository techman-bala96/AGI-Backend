import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from app.schemas import (
    BlueprintCanvas,
    BlueprintData,
    BlueprintSlot,
    SlotBBox,
    SlotBBoxNormalized,
    SlotBrief,
)
from app.slot_instruction_parser import (
    DEFAULT_SHAPE_FRAME_MIN_SIDE_PX,
    brief_from_metadata,
    harvest_instruction_text_from_layer,
    is_instruction_layer_name,
    is_shape_frame_layer_name,
    is_slot_layer_name,
    metadata_from_layer,
    parse_shape_frame_slot,
    parse_slot_layer_name,
)
from app.slot_layer_info import parse_layer_info
from app.template_library.print_spec import normalize_look

try:
    from psd_tools import PSDImage
    from psd_tools.constants import Resource
except Exception:  # pragma: no cover
    PSDImage = None
    Resource = None


@dataclass
class ExtractedSlot:
    slot_name: str
    x: int
    y: int
    w: int
    h: int
    mask_type: str
    vector_path: list[Any] | None
    mask_path: str | None
    transform_matrix: list[float] | None
    z_index: int
    blend_mode: str | None
    instruction_text: str | None = None
    slot_brief: dict[str, Any] | None = None
    raw_layer_name: str | None = None
    layer_info: dict[str, Any] | None = None


def _safe_bbox(layer: Any) -> tuple[int, int, int, int] | None:
    bbox = getattr(layer, "bbox", None)
    if bbox:
        # psd-tools may expose bbox as object (x1/y1/x2/y2) or tuple-like.
        if all(hasattr(bbox, attr) for attr in ("x1", "y1", "x2", "y2")):
            x1 = int(getattr(bbox, "x1", 0))
            y1 = int(getattr(bbox, "y1", 0))
            x2 = int(getattr(bbox, "x2", 0))
            y2 = int(getattr(bbox, "y2", 0))
            if x2 > x1 and y2 > y1:
                return x1, y1, x2 - x1, y2 - y1
        try:
            x1, y1, x2, y2 = [int(v) for v in bbox]
            if x2 > x1 and y2 > y1:
                return x1, y1, x2 - x1, y2 - y1
        except Exception:
            pass

    # Fallback geometry extraction for layers where bbox is absent/empty.
    left = getattr(layer, "left", None)
    top = getattr(layer, "top", None)
    right = getattr(layer, "right", None)
    bottom = getattr(layer, "bottom", None)
    if None not in (left, top, right, bottom):
        x1, y1, x2, y2 = int(left), int(top), int(right), int(bottom)
        if x2 > x1 and y2 > y1:
            return x1, y1, x2 - x1, y2 - y1

    width = getattr(layer, "width", None)
    height = getattr(layer, "height", None)
    if width and height and int(width) > 0 and int(height) > 0:
        x = int(getattr(layer, "left", 0) or 0)
        y = int(getattr(layer, "top", 0) or 0)
        return x, y, int(width), int(height)

    return None


def _detect_mask_type(layer: Any) -> str:
    if getattr(layer, "has_vector_mask", lambda: False)():
        return "vector"
    if getattr(layer, "has_mask", lambda: False)():
        return "raster"
    if getattr(layer, "clipping", False):
        return "alpha"
    return "alpha"


def _extract_vector_path(layer: Any) -> list[Any] | None:
    vector_mask = getattr(layer, "vector_mask", None)
    if not vector_mask:
        return None
    paths = []
    for subpath in getattr(vector_mask, "paths", []):
        points = []
        for knot in getattr(subpath, "knots", []):
            points.append(
                {
                    "anchor": getattr(knot, "anchor", None),
                    "leaving": getattr(knot, "leaving", None),
                    "preceding": getattr(knot, "preceding", None),
                }
            )
        paths.append(points)
    return paths or None


def _extract_transform_matrix(layer: Any) -> list[float] | None:
    matrix = getattr(layer, "transform", None)
    if matrix is None:
        return [1, 0, 0, 1, 0, 0]
    try:
        return [float(v) for v in matrix]
    except Exception:
        return [1, 0, 0, 1, 0, 0]


def _collect_instruction_texts(layer: Any) -> list[str]:
    texts: list[str] = []

    def walk(node: Any) -> None:
        name = str(getattr(node, "name", "") or "").strip()
        if is_instruction_layer_name(name):
            harvested = harvest_instruction_text_from_layer(node)
            if harvested:
                texts.append(harvested)
        if getattr(node, "is_group", lambda: False)():
            for child in node:
                walk(child)

    if getattr(layer, "is_group", lambda: False)():
        for child in layer:
            walk(child)
    # Clipped layers sitting above a shape often carry notes in some packs.
    for clipped in getattr(layer, "clip_layers", []) or []:
        walk(clipped)
    return texts


def _parent_group_name(layer: Any) -> str | None:
    parent = getattr(layer, "parent", None)
    if parent is None:
        return None
    # PSDImage root is not a named group.
    name = getattr(parent, "name", None)
    if name is None:
        return None
    return str(name).strip() or None


def _clamp_bbox_to_canvas(
    x: int, y: int, w: int, h: int, canvas_w: int, canvas_h: int
) -> tuple[int, int, int, int] | None:
    """Intersect slot geometry with canvas (Drive packs often bleed past edges)."""
    x2, y2 = x + w, y + h
    nx1 = max(0, min(x, canvas_w))
    ny1 = max(0, min(y, canvas_h))
    nx2 = max(0, min(x2, canvas_w))
    ny2 = max(0, min(y2, canvas_h))
    if nx2 <= nx1 or ny2 <= ny1:
        return None
    return nx1, ny1, nx2 - nx1, ny2 - ny1


def _is_info_photo_candidate(layer: Any, *, min_side_px: int = DEFAULT_SHAPE_FRAME_MIN_SIDE_PX) -> bool:
    """A layer whose name carries slot info is a photo slot when it is a frame-sized, non-text layer."""
    bbox = _safe_bbox(layer)
    if not bbox:
        return False
    if min(bbox[2], bbox[3]) < min_side_px:
        return False
    if str(getattr(layer, "kind", "") or "").lower() == "type":
        return False
    return not getattr(layer, "is_group", lambda: False)()


def _is_shape_frame_photo_candidate(
    layer: Any,
    name: str,
    *,
    min_side_px: int = DEFAULT_SHAPE_FRAME_MIN_SIDE_PX,
) -> bool:
    if not is_shape_frame_layer_name(name):
        return False
    bbox = _safe_bbox(layer)
    if not bbox:
        return False
    _x, _y, w, h = bbox
    if min(w, h) < min_side_px:
        return False
    kind = str(getattr(layer, "kind", "") or "").lower()
    # Skip type layers even if misnamed; accept shape / fill / vector-masked / pixel frames.
    if kind == "type":
        return False
    if kind in {"shape", "solidcolorfill", "pixel", ""}:
        return True
    if getattr(layer, "has_vector_mask", lambda: False)():
        return True
    # Unknown kind but name + size passed — still treat as a frame.
    return True


def _unique_slot_name(base: str, existing: set[str]) -> str:
    unique_name = base
    suffix = 2
    while unique_name in existing:
        unique_name = f"{base}-{suffix}"
        suffix += 1
    return unique_name


def _walk_slot_groups(
    psd: Any,
    *,
    canvas_size: tuple[int, int],
    min_shape_side_px: int = DEFAULT_SHAPE_FRAME_MIN_SIDE_PX,
    event_type: str | None = None,
) -> list[ExtractedSlot]:
    slots: list[ExtractedSlot] = []
    z_counter = 0
    canvas_w, canvas_h = canvas_size

    def walk(layer: Any) -> None:
        nonlocal z_counter
        full_name = str(getattr(layer, "name", "")).strip()
        # Slot info typed after "||" (placing / rule / edit) is split off first,
        # so the original name still drives slot detection.
        info = parse_layer_info(full_name, event=event_type)
        name = info["base_name"] if info["has_info"] else full_name
        bbox = None
        instruction_text: str | None = None
        brief_dict: dict[str, Any] | None = None
        slot_name: str | None = None

        if is_slot_layer_name(name):
            bbox = _safe_bbox(layer)
            if bbox:
                extra = " ".join(_collect_instruction_texts(layer)).strip() or None
                meta = metadata_from_layer(layer)
                if meta:
                    brief = brief_from_metadata(meta, name)
                    slot_name = str(meta.get("slot_name") or "").strip() or parse_slot_layer_name(name)[0]
                    instruction_text = meta.get("instruction") or brief.free_text
                    brief_dict = brief.to_dict()
                else:
                    slot_name, instruction_text, brief = parse_slot_layer_name(
                        name,
                        parent_group_name=_parent_group_name(layer),
                        extra_free_text=extra,
                    )
                    brief_dict = brief.to_dict()
        elif _is_shape_frame_photo_candidate(layer, name, min_side_px=min_shape_side_px):
            bbox = _safe_bbox(layer)
            if bbox:
                slot_name, instruction_text, brief = parse_shape_frame_slot(name)
                brief_dict = brief.to_dict()
        elif info["has_info"] and _is_info_photo_candidate(layer, min_side_px=min_shape_side_px):
            bbox = _safe_bbox(layer)
            if bbox:
                if name:
                    slot_name, instruction_text, brief = parse_shape_frame_slot(name)
                else:
                    slot_name, instruction_text, brief = parse_shape_frame_slot(f"slot-{len(slots) + 1:02d}")
                brief.needs_briefing = None
                brief.source = "layer_info"
                brief_dict = brief.to_dict()

        if bbox and slot_name:
            x, y, w, h = bbox
            clamped = _clamp_bbox_to_canvas(x, y, w, h, canvas_w, canvas_h)
            if clamped:
                x, y, w, h = clamped
                unique_name = _unique_slot_name(slot_name, {s.slot_name for s in slots})
                slots.append(
                    ExtractedSlot(
                        slot_name=unique_name,
                        x=x,
                        y=y,
                        w=w,
                        h=h,
                        mask_type=_detect_mask_type(layer),
                        vector_path=_extract_vector_path(layer),
                        mask_path=None,
                        transform_matrix=_extract_transform_matrix(layer),
                        z_index=z_counter,
                        blend_mode=str(getattr(layer, "blend_mode", "normal")),
                        instruction_text=instruction_text,
                        slot_brief=brief_dict,
                        raw_layer_name=full_name,
                        layer_info=info if info["has_info"] else None,
                    )
                )
                z_counter += 1

        if getattr(layer, "is_group", lambda: False)():
            for child in layer:
                walk(child)

    for root in psd:
        walk(root)
    return slots


def _extract_document_meta(psd: Any) -> dict[str, Any]:
    """Pull print catalog fields from the PSD header / resolution resource."""
    color_mode = None
    bit_depth = None
    resolution_dpi = None
    record = getattr(psd, "_record", None)
    header = getattr(psd, "header", None) or getattr(record, "header", None)
    if header is not None:
        raw_mode = getattr(header, "color_mode", None)
        if raw_mode is not None:
            color_mode = str(raw_mode).split(".")[-1]
        depth = getattr(header, "depth", None)
        if depth is not None:
            bit_depth = int(depth)
    if bit_depth is None and getattr(psd, "depth", None) is not None:
        bit_depth = int(psd.depth)
    if color_mode is None and getattr(psd, "color_mode", None) is not None:
        color_mode = str(psd.color_mode).split(".")[-1]
    if color_mode and color_mode.isdigit():
        color_mode = {0: "BITMAP", 1: "GRAYSCALE", 3: "RGB", 4: "CMYK"}.get(int(color_mode), color_mode)
    if Resource is not None:
        try:
            resources = getattr(psd, "image_resources", None)
            if resources is not None:
                info = resources.get_data(Resource.RESOLUTION_INFO)
                if info is not None:
                    # Fixed-point 16.16 pixels-per-inch in many PSDs.
                    horizontal = int(getattr(info, "horizontal", 0) or 0)
                    if horizontal > 0:
                        resolution_dpi = horizontal >> 16 if horizontal > 10_000 else horizontal
        except Exception:
            resolution_dpi = None
    return {
        "color_mode": color_mode,
        "bit_depth": bit_depth,
        "resolution_dpi": resolution_dpi,
    }


def _safe_mask_filename(slot_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", slot_name).strip("._") or "slot"
    return f"{cleaned}.png"


def _save_slot_masks(slots: list[ExtractedSlot], masks_dir: Path, canvas_size: tuple[int, int]) -> list[ExtractedSlot]:
    masks_dir.mkdir(parents=True, exist_ok=True)
    width, height = canvas_size
    out: list[ExtractedSlot] = []
    for slot in slots:
        mask_name = _safe_mask_filename(slot.slot_name)
        rel_mask = f"masks/{mask_name}"
        mask_path = masks_dir / mask_name
        mask = Image.new("L", (width, height), color=0)
        region = Image.new("L", (max(slot.w, 1), max(slot.h, 1)), color=255)
        mask.paste(region, (slot.x, slot.y))
        mask.save(mask_path)
        out.append(
            ExtractedSlot(
                slot_name=slot.slot_name,
                x=slot.x,
                y=slot.y,
                w=slot.w,
                h=slot.h,
                mask_type=slot.mask_type,
                vector_path=slot.vector_path,
                mask_path=rel_mask,
                transform_matrix=slot.transform_matrix,
                z_index=slot.z_index,
                blend_mode=slot.blend_mode,
                instruction_text=slot.instruction_text,
                slot_brief=slot.slot_brief,
                raw_layer_name=slot.raw_layer_name,
                layer_info=slot.layer_info,
            )
        )
    return out


def _is_overlap(a: ExtractedSlot, b: ExtractedSlot) -> bool:
    ax2 = a.x + a.w
    ay2 = a.y + a.h
    bx2 = b.x + b.w
    by2 = b.y + b.h
    return a.x < bx2 and ax2 > b.x and a.y < by2 and ay2 > b.y


def _save_schematic_preview(psd: Any, preview_path: Path, width: int, height: int) -> None:
    """Empty-slot preview for a print-size PSD. Photographs are not read."""
    longest = max(width, height, 1)
    scale = min(1.0, 1400 / longest)
    pw, ph = max(1, int(width * scale)), max(1, int(height * scale))
    draw_ready = Image.new("RGB", (pw, ph), (226, 214, 198))
    for layer in psd:
        name = str(getattr(layer, "name", "") or "")
        if name.strip().lower() == "background":
            continue
        bbox = _safe_bbox(layer)
        if not bbox:
            continue
        x, y, w, h = bbox
        box = (
            int(x * scale),
            int(y * scale),
            max(1, int(w * scale)),
            max(1, int(h * scale)),
        )
        tile = Image.new("RGB", (box[2], box[3]), (166, 158, 150))
        draw_ready.paste(tile, (box[0], box[1]))
    draw_ready.save(preview_path)


def extract_psd_blueprint(
    *,
    template_id: str,
    event_type: str,
    orientation: str,
    sheet_size: str,
    style_type: str,
    psd_path: Path,
    preview_path: Path,
    blueprint_path: Path,
    masks_dir: Path,
    style_family: str | None = None,
    resolution_dpi: int | None = None,
    color_mode: str | None = None,
    bit_depth: int | None = None,
    min_shape_side_px: int = DEFAULT_SHAPE_FRAME_MIN_SIDE_PX,
) -> BlueprintData:
    if PSDImage is None:
        raise RuntimeError("psd-tools is not available in this environment.")

    psd = PSDImage.open(psd_path)
    record = getattr(psd, "_record", None)
    header = getattr(record, "header", None)
    canvas_width = int(getattr(header, "width", 0) or getattr(psd, "width", 0) or 0)
    canvas_height = int(getattr(header, "height", 0) or getattr(psd, "height", 0) or 0)
    # Print canvases are tens of megapixels at 16-bit. Decode a schematic
    # preview instead of inflating the full composite in the API process.
    if canvas_width * canvas_height > 8_000_000:
        _save_schematic_preview(psd, preview_path, canvas_width, canvas_height)
    else:
        composite = psd.composite()
        if composite is None:
            raise ValueError("Could not render PSD preview.")
        if getattr(composite, "mode", "") in {"RGB", "RGBA", "L"}:
            composite.save(preview_path)
        else:
            composite.convert("RGB").save(preview_path)
        canvas_width, canvas_height = composite.size

    doc_meta = _extract_document_meta(psd)
    resolved_dpi = resolution_dpi if resolution_dpi is not None else doc_meta.get("resolution_dpi")
    resolved_color = color_mode or doc_meta.get("color_mode")
    resolved_bits = bit_depth if bit_depth is not None else doc_meta.get("bit_depth")
    resolved_family = normalize_look(style_family) if style_family else None

    slots = _walk_slot_groups(
        psd,
        canvas_size=(canvas_width, canvas_height),
        min_shape_side_px=min_shape_side_px,
        event_type=event_type,
    )
    large_canvas = canvas_width * canvas_height > 8_000_000
    if not large_canvas:
        slots = _save_slot_masks(slots, masks_dir, (canvas_width, canvas_height))

    if not slots:
        raise ValueError(
            "No slots detected. Name photo placeholders as slot-* "
            "(or Frame/Photo N), or use large Rectangle/Ellipse shape frames."
        )

    for slot in slots:
        if slot.w <= 0 or slot.h <= 0:
            raise ValueError(f"Invalid slot dimensions for {slot.slot_name}.")
        if not slot.mask_path and not large_canvas:
            raise ValueError(f"Mask missing for {slot.slot_name}.")

    sorted_slots = sorted(slots, key=lambda item: item.z_index)
    overlap_map: dict[str, list[str]] = {}
    for i, slot in enumerate(sorted_slots):
        overlap_map[slot.slot_name] = []
        for j, other in enumerate(sorted_slots):
            if i == j:
                continue
            if _is_overlap(slot, other):
                overlap_map[slot.slot_name].append(other.slot_name)

    blueprint = BlueprintData(
        template_id=template_id,
        event_type=event_type,
        orientation=orientation,
        sheet_size=sheet_size,
        style_type=style_type,
        style_family=resolved_family,
        resolution_dpi=resolved_dpi,
        color_mode=resolved_color,
        bit_depth=resolved_bits,
        canvas=BlueprintCanvas(width=canvas_width, height=canvas_height),
        slots=[
            BlueprintSlot(
                slot_name=s.slot_name,
                bbox=SlotBBox(x=s.x, y=s.y, w=s.w, h=s.h),
                bbox_norm=SlotBBoxNormalized(
                    x=round(s.x / canvas_width, 6),
                    y=round(s.y / canvas_height, 6),
                    w=round(s.w / canvas_width, 6),
                    h=round(s.h / canvas_height, 6),
                ),
                instruction_text=s.instruction_text,
                slot_brief=SlotBrief.model_validate(s.slot_brief) if s.slot_brief else None,
                mask_type=s.mask_type,
                vector_path=s.vector_path,
                mask_path=s.mask_path,
                transform_matrix=s.transform_matrix,
                z_index=s.z_index,
                blend_mode=s.blend_mode,
                overlaps_with=overlap_map.get(s.slot_name, []),
                layer_info=s.layer_info,
            )
            for s in sorted_slots
        ],
    )

    blueprint_path.parent.mkdir(parents=True, exist_ok=True)
    blueprint_path.write_text(json.dumps(blueprint.model_dump(exclude_none=True), indent=2), encoding="utf-8")
    return blueprint
