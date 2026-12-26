"""Template use-cases: filesystem + blueprint extraction + repository (SRP per layer)."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.blueprint import extract_psd_blueprint
from app.models import Template, TemplateSlot
from app.rendering import render_template
from app.repositories.template_repository import TemplateRepository
from app.schemas import BlueprintSheet, BlueprintSlot, SlotBrief, TemplateDetail, TemplateOut
from app.storage import (
    build_template_folder,
    ensure_dir,
    public_storage_url,
    relative_to_storage,
)


def _slot_row_to_blueprint(s: TemplateSlot) -> BlueprintSlot:
    vd = s.vector_data or {}
    brief_raw = vd.get("slot_brief")
    slot_brief = None
    if isinstance(brief_raw, dict) and brief_raw:
        try:
            slot_brief = SlotBrief.model_validate(brief_raw)
        except Exception:
            slot_brief = None
    return BlueprintSlot(
        slot_name=s.slot_name,
        bbox={"x": s.x, "y": s.y, "w": s.width, "h": s.height},
        bbox_norm=vd.get("bbox_norm"),
        instruction_text=vd.get("instruction_text"),
        slot_brief=slot_brief,
        mask_type=s.mask_type,
        vector_path=vd.get("vector_path") if s.vector_data else None,
        mask_path=s.mask_path,
        transform_matrix=s.transform_matrix,
        z_index=s.z_index,
        blend_mode=s.blend_mode,
        overlaps_with=vd.get("overlaps_with", []),
        layer_info=vd.get("layer_info"),
    )


class TemplateService:
    """Orchestrates template lifecycle; depends on TemplateRepository port, not raw SQL."""

    def __init__(self, session: AsyncSession, templates: TemplateRepository) -> None:
        self._session = session
        self._templates = templates

    async def upload_from_psd(
        self,
        *,
        event_type: str,
        orientation: str,
        sheet_size: str,
        style_type: str,
        template_file: UploadFile,
        style_family: str | None = None,
        resolution_dpi: int | None = None,
        color_mode: str | None = None,
        bit_depth: int | None = None,
    ) -> TemplateDetail:
        if not template_file.filename or not template_file.filename.lower().endswith(".psd"):
            raise ValueError("Only PSD uploads are supported.")

        from app.template_library.print_spec import infer_look_from_style_type, normalize_look

        family = normalize_look(style_family) if style_family else infer_look_from_style_type(style_type)

        template_id = str(uuid.uuid4())
        folder = build_template_folder(event_type, orientation, sheet_size, style_type, template_id)
        masks_dir = folder / "masks"
        ensure_dir(masks_dir)

        psd_path = folder / "template.psd"
        preview_path = folder / "preview.png"
        blueprint_path = folder / "blueprint.json"

        psd_bytes = await template_file.read()
        psd_path.write_bytes(psd_bytes)

        try:
            blueprint = extract_psd_blueprint(
                template_id=template_id,
                event_type=event_type,
                orientation=orientation,
                sheet_size=sheet_size,
                style_type=style_type,
                psd_path=psd_path,
                preview_path=preview_path,
                blueprint_path=blueprint_path,
                masks_dir=masks_dir,
                style_family=family,
                resolution_dpi=resolution_dpi,
                color_mode=color_mode,
                bit_depth=bit_depth,
            )
        except Exception as exc:
            raise ValueError(f"Template extraction failed: {exc}") from exc

        template = Template(
            id=template_id,
            event_type=event_type,
            orientation=orientation,
            sheet_size=sheet_size,
            style_type=style_type,
            style_family=blueprint.style_family,
            resolution_dpi=blueprint.resolution_dpi,
            color_mode=blueprint.color_mode,
            bit_depth=blueprint.bit_depth,
            folder_path=relative_to_storage(folder),
            preview_url=public_storage_url(relative_to_storage(preview_path)),
            blueprint_path=public_storage_url(relative_to_storage(blueprint_path)),
            canvas_width=blueprint.canvas.width,
            canvas_height=blueprint.canvas.height,
        )
        await self._templates.add(template)

        slot_items: list[BlueprintSlot] = []
        for slot in blueprint.slots:
            await self._templates.add_slot(
                TemplateSlot(
                    template_id=template_id,
                    slot_name=slot.slot_name,
                    x=slot.bbox.x,
                    y=slot.bbox.y,
                    width=slot.bbox.w,
                    height=slot.bbox.h,
                    mask_type=slot.mask_type,
                    mask_path=public_storage_url(relative_to_storage(folder / (slot.mask_path or "")))
                    if slot.mask_path
                    else None,
                    vector_data={
                        "vector_path": slot.vector_path,
                        "bbox_norm": slot.bbox_norm.model_dump() if slot.bbox_norm else None,
                        "overlaps_with": slot.overlaps_with,
                        "instruction_text": slot.instruction_text,
                        "slot_brief": slot.slot_brief.model_dump(exclude_none=True)
                        if slot.slot_brief
                        else None,
                        "layer_info": slot.layer_info,
                    },
                    transform_matrix=slot.transform_matrix,
                    z_index=slot.z_index,
                    blend_mode=slot.blend_mode,
                )
            )
            slot_items.append(slot)

        await self._session.commit()
        await self._session.refresh(template)
        # Read only the column values: TemplateOut.slots would otherwise lazy-load
        # ORM rows, which fails under asyncio and are not BlueprintSlot shapes.
        from sqlalchemy import inspect as sa_inspect

        columns = {attr.key: getattr(template, attr.key) for attr in sa_inspect(template).mapper.column_attrs}

        return TemplateDetail(
            **TemplateOut.model_validate(columns).model_dump(exclude={"slots"}),
            slots=slot_items,
        )

    async def list_templates(
        self,
        *,
        event_type: str | None = None,
        orientation: str | None = None,
        sheet_size: str | None = None,
        style_type: str | None = None,
        style_family: str | None = None,
        resolution_dpi: int | None = None,
        bit_depth: int | None = None,
        color_mode: str | None = None,
    ) -> list[TemplateOut]:
        from app.template_library.print_spec import (
            normalize_look,
            normalize_orientation,
            normalize_sheet_size,
        )

        if style_family:
            style_family = normalize_look(style_family)
        if orientation:
            orientation = normalize_orientation(orientation)
        library_size = sheet_size
        library_size_ok = True
        if sheet_size:
            try:
                library_size = normalize_sheet_size(sheet_size)
                sheet_size = library_size
            except ValueError:
                # Uploaded templates may use a size outside the print library.
                library_size_ok = False
        items = await self._templates.list_filtered(
            event_type=event_type,
            orientation=orientation,
            sheet_size=sheet_size,
            style_type=style_type,
            style_family=style_family,
            resolution_dpi=resolution_dpi,
            bit_depth=bit_depth,
            color_mode=color_mode,
        )
        records = [TemplateOut.model_validate(item) for item in items]
        gambit_filters = any(
            value is not None
            for value in (
                event_type,
                orientation,
                sheet_size,
                style_family,
                resolution_dpi,
                bit_depth,
                color_mode,
            )
        )
        if gambit_filters and style_type is None and library_size_ok:
            from app.template_library.catalog_view import list_gambits

            library = list_gambits(
                event_type=event_type,
                orientation=orientation,
                sheet_size=library_size,
                style_family=style_family,
                resolution_dpi=resolution_dpi,
                bit_depth=bit_depth,
                color_mode=color_mode,
                limit=60,
            )
            seen = {item.id for item in records}
            records.extend(item for item in library if item.id not in seen)
        return records

    def _load_blueprint_extras(self, template: Template) -> tuple[list[BlueprintSheet], int | None, str | None]:
        """Read multi-sheet metadata from on-disk blueprint.json when present."""
        blueprint_url = template.blueprint_path or ""
        rel = blueprint_url.split("/storage/", 1)[-1] if "/storage/" in blueprint_url else None
        if not rel:
            return [], None, None
        blueprint_file = Path("storage") / rel
        if not blueprint_file.exists():
            return [], None, None
        try:
            raw = json.loads(blueprint_file.read_text(encoding="utf-8"))
        except Exception:
            return [], None, None
        sheets_raw = raw.get("sheets") or []
        sheets: list[BlueprintSheet] = []
        for item in sheets_raw:
            try:
                sheets.append(BlueprintSheet.model_validate(item))
            except Exception:
                continue
        return sheets, raw.get("sheet_count"), raw.get("library_key")

    async def get_template_detail(self, template_id: str) -> TemplateDetail | None:
        from app.template_library.catalog_view import library_detail

        template = await self._templates.get_with_slots(template_id)
        if not template:
            return library_detail(template_id)
        slots = [
            _slot_row_to_blueprint(s)
            for s in sorted(template.slots, key=lambda slot: slot.z_index)
        ]
        sheets, sheet_count, library_key = self._load_blueprint_extras(template)
        return TemplateDetail(
            **TemplateOut.model_validate(template).model_dump(),
            slots=slots,
            sheets=sheets,
            sheet_count=sheet_count if sheet_count is not None else (len(sheets) or None),
            library_key=library_key,
        )

    async def get_template_slots(self, template_id: str) -> list[BlueprintSlot] | None:
        from app.template_library.catalog_view import library_detail

        template = await self._templates.get_with_slots(template_id)
        if not template:
            detail = library_detail(template_id)
            return detail.slots if detail else None
        return [
            _slot_row_to_blueprint(s)
            for s in sorted(template.slots, key=lambda slot: slot.z_index)
        ]

    async def update_slot_instruction(
        self,
        template_id: str,
        slot_name: str,
        instruction_text: str,
        slot_brief: SlotBrief | dict | None = None,
    ) -> BlueprintSlot | None:
        slot = await self._templates.get_slot(template_id, slot_name)
        if not slot:
            return None
        vector_data = dict(slot.vector_data or {})
        vector_data["instruction_text"] = instruction_text
        if slot_brief is not None:
            if isinstance(slot_brief, SlotBrief):
                vector_data["slot_brief"] = slot_brief.model_dump(exclude_none=True)
            elif isinstance(slot_brief, dict):
                vector_data["slot_brief"] = slot_brief
        slot.vector_data = vector_data
        template = await self._templates.get_by_id(template_id)
        if template:
            self._sync_blueprint_slot_instruction(
                template,
                slot_name=slot_name,
                instruction_text=instruction_text,
                slot_brief=vector_data.get("slot_brief"),
            )
        await self._session.commit()
        await self._session.refresh(slot)
        return _slot_row_to_blueprint(slot)

    async def update_slot_layer_info(
        self,
        template_id: str,
        slot_name: str,
        *,
        placing: str | None,
        rule: str | None,
        edit: str | None,
    ) -> tuple[BlueprintSlot | None, dict | None]:
        """Replace a slot's placing / rule / edit without re-uploading the PSD.

        Returns (slot, None) on success, (None, info) when validation fails,
        and (None, None) when the slot does not exist.
        """
        from app.slot_layer_info import build_info

        slot = await self._templates.get_slot(template_id, slot_name)
        if not slot:
            return None, None
        template = await self._templates.get_by_id(template_id)
        event = getattr(template, "event_type", None) if template else None
        vector_data = dict(slot.vector_data or {})
        current = vector_data.get("layer_info") or {}
        base_name = current.get("base_name") or ""
        info = build_info({"placing": placing, "rule": rule, "edit": edit}, base_name=base_name, event=event)
        if not info["valid"]:
            return None, info
        info["source"] = "edited"
        vector_data["layer_info"] = info
        slot.vector_data = vector_data
        if template:
            self._sync_blueprint_slot_field(template, slot_name=slot_name, key="layer_info", value=info)
        await self._session.commit()
        await self._session.refresh(slot)
        return _slot_row_to_blueprint(slot), None

    def _sync_blueprint_slot_field(self, template: Template, *, slot_name: str, key: str, value) -> None:
        import json

        blueprint_url = template.blueprint_path or ""
        rel = blueprint_url.split("/storage/", 1)[-1] if "/storage/" in blueprint_url else None
        if not rel:
            return
        blueprint_file = Path("storage") / rel
        if not blueprint_file.exists():
            return
        try:
            data = json.loads(blueprint_file.read_text(encoding="utf-8"))
        except Exception:
            return
        for item in data.get("slots") or []:
            if item.get("slot_name") == slot_name:
                item[key] = value
                blueprint_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
                return

    def _sync_blueprint_slot_instruction(
        self,
        template: Template,
        *,
        slot_name: str,
        instruction_text: str,
        slot_brief: dict | None,
    ) -> None:
        import json

        blueprint_url = template.blueprint_path or ""
        rel = blueprint_url.split("/storage/", 1)[-1] if "/storage/" in blueprint_url else None
        if not rel:
            return
        blueprint_file = Path("storage") / rel
        if not blueprint_file.exists():
            return
        try:
            data = json.loads(blueprint_file.read_text(encoding="utf-8"))
        except Exception:
            return
        changed = False
        for item in data.get("slots") or []:
            if item.get("slot_name") == slot_name:
                item["instruction_text"] = instruction_text
                if slot_brief is not None:
                    item["slot_brief"] = slot_brief
                changed = True
                break
        if changed:
            blueprint_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    async def delete_template(self, template_id: str) -> bool:
        template = await self._templates.get_by_id(template_id)
        if not template:
            return False
        folder_rel = template.folder_path
        await self._templates.delete(template)
        await self._session.commit()
        folder = Path("storage") / folder_rel
        if folder.exists() and folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        return True

    async def render_template_png_async(self, template_id: str, files: list[UploadFile]) -> bytes | None:
        template = await self._templates.get_by_id(template_id)
        if not template:
            return None
        blueprint_url = template.blueprint_path
        rel = blueprint_url.split("/storage/", 1)[-1]
        blueprint_file = Path("storage") / rel
        if not blueprint_file.exists():
            return None

        images_dict: dict[str, bytes] = {}
        for upload in files:
            if not upload.filename:
                continue
            slot_name = Path(upload.filename).stem
            images_dict[slot_name] = await upload.read()

        return render_template(blueprint_file=blueprint_file, images_dict=images_dict)
