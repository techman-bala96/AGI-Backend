"""Create, publish, and read admin template sets."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from ..models.models import TemplateSet, TemplateSetFile
from ..repositories.template_set_repository import SqlAlchemyTemplateSetRepository
from ..schemas.template_set import TemplateSetCreateResult, set_response
from .admin_quality_gate import structural_problems
from .ingest_messages import explain_failure
from .psd_ingest import ingest_psd, write_bytes
from .spread_preview import render_spread_preview
from .template_set_catalog import CategoryError, normalize_categories, parse_category

STORAGE_ROOT = Path(__file__).resolve().parents[2] / "storage" / "template-sets"


def frames_from_blueprint(blueprint: dict, masks: dict | None = None) -> list[dict]:
    """Album frames for a blueprint. masks: slot_name -> visible-shape mask (slot_shape.slot_masks)."""
    masks = masks or {}
    canvas = blueprint.get("canvas") or {}
    width = float(canvas.get("width") or 1)
    height = float(canvas.get("height") or 1)
    frames = []
    for index, slot in enumerate(blueprint.get("slots") or []):
        bbox = slot.get("bbox") or {}
        norm = slot.get("bbox_norm") or {}
        from .slot_rules import effective_brief

        brief = effective_brief(slot, blueprint)
        from .slot_rules import layer_info_view

        layer_info = layer_info_view(slot, blueprint, blueprint.get("event_type"))["effective"]
        frames.append(
            {
                "slot_id": slot.get("slot_name") or f"slot_{index}",
                "x_pct": float(norm.get("x", (float(bbox.get("x") or 0) / width))) * 100.0,
                "y_pct": float(norm.get("y", (float(bbox.get("y") or 0) / height))) * 100.0,
                "w_pct": float(norm.get("w", (float(bbox.get("w") or 0) / width))) * 100.0,
                "h_pct": float(norm.get("h", (float(bbox.get("h") or 0) / height))) * 100.0,
                "z_index": int(slot.get("z_index") or index),
                "instructions": {
                    "instruction_text": slot.get("instruction_text"),
                    "slot_brief": brief,
                    "requirement": brief.get("requirement"),
                    "required_objects": brief.get("required_objects") or [],
                    "must_include_roles": brief.get("must_include_roles") or [],
                    "optional_roles": brief.get("optional_roles") or [],
                    "must_exclude_roles": brief.get("must_exclude_roles") or [],
                    "scene_type": brief.get("scene_type"),
                    "chapter": brief.get("chapter"),
                    "shot_type": brief.get("shot_type"),
                    "mask_type": slot.get("mask_type"),
                    **({"mask": masks[slot.get("slot_name")]} if slot.get("slot_name") in masks else {}),
                    "treatment": brief.get("treatment") or [],
                    "source": "admin_template_set",
                    "layer_info": layer_info if layer_info.get("has_info") else None,
                },
            }
        )
    return frames


def psd_members(named_payloads: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Expand a zip, or pass PSD bytes through. Rejects anything that is not a PSD."""
    out: list[tuple[str, bytes]] = []
    for filename, payload in named_payloads:
        lower = filename.lower()
        if lower.endswith(".zip"):
            try:
                archive = zipfile.ZipFile(io.BytesIO(payload))
            except zipfile.BadZipFile as exc:
                raise HTTPException(status_code=400, detail=f"{filename} is not a zip file") from exc
            for info in archive.infolist():
                name = Path(info.filename).name
                if not name or name.startswith(".") or info.is_dir():
                    continue
                if ".." in Path(info.filename).parts:
                    raise HTTPException(status_code=400, detail="zip contains a path outside the archive")
                if not name.lower().endswith(".psd"):
                    continue
                out.append((name, archive.read(info)))
        elif lower.endswith(".psd"):
            out.append((Path(filename).name, payload))
        else:
            raise HTTPException(status_code=400, detail=f"{filename} is not a PSD or a zip of PSDs")
    if not out:
        raise HTTPException(status_code=400, detail="Upload at least one PSD")
    seen: dict[str, bytes] = {}
    for name, payload in out:
        previous = seen.get(name)
        if previous is None:
            seen[name] = payload
            continue
        if previous != payload:
            raise HTTPException(status_code=409, detail=f"{name} is uploaded twice with different contents")
    return list(seen.items())


def publish_block_reason(statuses: list[str]) -> str | None:
    """A set can be published only when every file was accepted and at least one exists."""
    accepted = [status for status in statuses if status == "accepted"]
    rejected = [status for status in statuses if status != "accepted"]
    if not accepted or rejected:
        return "Publish requires every PSD to be accepted and at least one template"
    return None


def choose_template_source(published_sets: list, builtin: list) -> tuple[str, list]:
    """Published admin sets replace the built-in library. The library is the fallback."""
    if published_sets:
        return "admin", published_sets
    return "builtin", builtin


class TemplateSetService:
    def __init__(self, sets: SqlAlchemyTemplateSetRepository) -> None:
        self._sets = sets

    async def create(
        self,
        *,
        name: str,
        event: str,
        look: str,
        orientation: str,
        size: str,
        payloads: list[tuple[str, bytes]],
        user_id: int | None,
        categories: list[str] | str | None = None,
        visibility: str = "global",
        design: dict | None = None,
        auto_ready: bool = False,
    ) -> TemplateSetCreateResult:
        try:
            category = parse_category(event=event, look=look, orientation=orientation, size=size)
        except CategoryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not name.strip():
            raise HTTPException(status_code=400, detail="name is required")
        files = psd_members(payloads) if payloads else []
        if not files and not design:
            raise HTTPException(status_code=400, detail="Add at least one PSD or a design")
        row = TemplateSet(
            name=name.strip(),
            event_slug=category["event"],
            look=category["look"],
            orientation=category["orientation"],
            sheet_size=category["size"],
            categories=normalize_categories(categories),
            visibility="private" if visibility == "private" else "global",
            owner_user_id=user_id,
            version=1,
            status="draft",
            created_by=user_id,
        )
        await self._sets.add(row)
        await self._sets.flush()
        await self._store_files(row, files, category, start=0)
        if design:
            await self._store_design(row, design, category, start=len(files))
        await self._sets.commit()
        if auto_ready:
            try:
                await self.set_status(row.id, "published")
            except HTTPException:
                pass
        loaded = await self._sets.get(row.id)
        result = TemplateSetCreateResult(**set_response(loaded, file_urls=self._urls(loaded)).model_dump())
        result.accepted = sum(1 for item in result.files if item.status == "accepted")
        result.rejected = sum(1 for item in result.files if item.status != "accepted")
        return result

    async def replace_file(self, set_id: int, file_id: int, filename: str, payload: bytes) -> TemplateSetCreateResult:
        row = await self._require(set_id)
        if row.status == "archived":
            raise HTTPException(status_code=409, detail="Archived sets cannot be edited")
        target = await self._sets.get_file(set_id, file_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Template not found")
        category = {
            "event": row.event_slug,
            "look": row.look,
            "orientation": row.orientation,
            "size": row.sheet_size,
            "template_id": f"set-{row.id}-file-{file_id}",
        }
        report = self._inspect(Path(filename).name, payload, row.id, target.sort_order or 0, category)
        target.filename = report["filename"]
        target.status = report["status"]
        target.problems = report["problems"]
        target.psd_path = report["psd_path"]
        target.thumbnail_path = report["thumbnail_path"]
        target.blueprint = report["blueprint"]
        target.canvas_width = report["canvas_width"]
        target.canvas_height = report["canvas_height"]
        target.dpi = report["dpi"]
        target.slot_count = report["slot_count"]
        row.version = int(row.version or 1) + 1
        if row.status == "published" and report["status"] != "accepted":
            row.status = "draft"
            row.published_at = None
        await self._sets.commit()
        loaded = await self._sets.get(set_id)
        result = TemplateSetCreateResult(**set_response(loaded, file_urls=self._urls(loaded)).model_dump())
        result.accepted = sum(1 for item in result.files if item.status == "accepted")
        result.rejected = sum(1 for item in result.files if item.status != "accepted")
        return result

    async def set_status(self, set_id: int, status: str) -> dict:
        row = await self._require(set_id)
        if status == "published":
            reason = publish_block_reason([item.status for item in row.files or []])
            if reason:
                raise HTTPException(status_code=409, detail=reason)
            accepted = [item for item in row.files or [] if item.status == "accepted"]
            from .slot_rules import file_slot_views, sentences_for

            rule_problems = []
            extra = []
            for item in accepted:
                blueprint = item.blueprint or {}
                extra = list(blueprint.get("extra_subject_tags") or extra)
                rule_problems.extend(
                    sentences_for(item.filename, file_slot_views(blueprint), row.event_slug, extra)
                )
            if rule_problems:
                raise HTTPException(status_code=409, detail={"problems": rule_problems})
            row.status = "published"
            row.published_at = datetime.now(timezone.utc)
        elif status == "draft":
            row.status = "draft"
            row.published_at = None
        elif status == "archived":
            row.status = "archived"
            row.published_at = None
        else:
            raise HTTPException(status_code=400, detail="status must be published, draft, or archived")
        await self._sets.commit()
        loaded = await self._sets.get(set_id)
        return set_response(loaded, file_urls=self._urls(loaded)).model_dump()

    async def set_tags(self, set_id: int, *, event: str, categories) -> dict:
        """Change the event and sub-categories a set is filed under."""
        from .template_set_catalog import normalize_event

        row = await self._require(set_id)
        try:
            row.event_slug = normalize_event(event)
        except CategoryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        row.categories = normalize_categories(categories)
        await self._sets.commit()
        loaded = await self._sets.get(set_id)
        return set_response(loaded, file_urls=self._urls(loaded)).model_dump()

    async def ready_sets(self, *, event: str, categories: list[str] | None = None, viewer_id: int | None = None) -> list[dict]:
        """Published sets for one event that this viewer may see; more shared categories come first."""
        rows = await self._sets.list_sets(event=event, status="published", viewer_id=viewer_id)
        wanted = set(normalize_categories(categories))
        scored = []
        for index, row in enumerate(rows):
            overlap = len(wanted & set(row.categories or [])) if wanted else 0
            scored.append((-overlap, index, row))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [set_response(row, file_urls=self._urls(row, public=True)).model_dump() for _, _, row in scored]

    async def delete(self, set_id: int) -> None:
        row = await self._require(set_id)
        if row.status == "published":
            raise HTTPException(status_code=409, detail="Unpublish the set before deleting it")
        await self._sets.delete(row)

    @staticmethod
    def visible_to(row, viewer_id: int | None) -> bool:
        return (getattr(row, "visibility", None) or "global") != "private" or (viewer_id is not None and row.owner_user_id == viewer_id)

    async def get(self, set_id: int, *, published_only: bool, viewer_id: int | None = None, check_owner: bool = True) -> dict:
        row = await self._sets.get(set_id)
        if row is None or (published_only and row.status != "published") or (check_owner and not self.visible_to(row, viewer_id)):
            raise HTTPException(status_code=404, detail="Template set not found")
        return set_response(row, file_urls=self._urls(row, public=published_only)).model_dump()

    async def list_sets(self, **filters) -> list[dict]:
        rows = await self._sets.list_sets(**filters)
        return [set_response(row, file_urls=self._urls(row, public=filters.get("status") == "published")).model_dump() for row in rows]

    async def thumbnail_path(self, set_id: int, file_id: int, *, published_only: bool, viewer_id: int | None = None, check_owner: bool = True) -> Path:
        row = await self._sets.get(set_id)
        if row is None or (published_only and row.status != "published") or (check_owner and not self.visible_to(row, viewer_id)):
            raise HTTPException(status_code=404, detail="Template set not found")
        target = next((item for item in row.files or [] if item.id == file_id), None)
        if target is None or not target.thumbnail_path:
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        path = Path(target.thumbnail_path)
        if not path.exists():
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        return path

    async def slot_rules(self, set_id: int) -> dict:
        row = await self._require(set_id)
        from .slot_rules import file_slot_views, layer_info_vocabulary, sentences_for, vocabulary

        files = []
        problems = []
        extra: list[str] = []
        dirty = False
        for item in row.files or []:
            blueprint = item.blueprint or {}
            if blueprint and item.psd_path and item.status == "accepted":
                from .slot_split import normalize_blueprint

                blueprint, split_changed = await asyncio.to_thread(normalize_blueprint, item.psd_path, blueprint, item.filename)
                if split_changed or blueprint is not item.blueprint and blueprint.get("slot_split_version") != (item.blueprint or {}).get("slot_split_version"):
                    item.blueprint = blueprint
                    item.slot_count = len(blueprint.get("slots") or [])
                    dirty = True
            extra = list(dict.fromkeys(extra + list(blueprint.get("extra_subject_tags") or [])))
            views = file_slot_views(blueprint, row.event_slug) if item.status == "accepted" else []
            design_paths = {slot.get("slot_name"): slot for slot in blueprint.get("slots") or [] if slot.get("design_path")}
            for view in views:
                slot = design_paths.get(view["slot_name"])
                if slot is not None:
                    path = slot["design_path"]
                    view["visible"] = {"path": path, "stack": int(slot.get("z_index") or 0), "hidden": False, "outline": path, "shown": path}
            if views and item.psd_path:
                from .slot_visibility import cached_visible_paths

                shapes = await asyncio.to_thread(cached_visible_paths, item.psd_path, blueprint)
                for view in views:
                    shape = shapes.get(view["slot_name"])
                    if shape is not None:
                        view["visible"] = shape
            problems.extend(sentences_for(item.filename, views, row.event_slug, extra))
            files.append(
                {
                    "file_id": item.id,
                    "filename": item.filename,
                    "status": item.status,
                    "thumbnail_url": self._urls(row).get(item.id),
                    "canvas": {"width": item.canvas_width, "height": item.canvas_height, "dpi": item.dpi},
                    "slots": views,
                }
            )
        if dirty:
            await self._sets.commit()
        return {
            "set_id": row.id,
            "name": row.name,
            "version": int(row.version or 1),
            "status": row.status,
            "event": row.event_slug,
            "look": row.look,
            "vocabulary": vocabulary(row.event_slug, extra),
            "layer_info_vocabulary": layer_info_vocabulary(row.event_slug),
            "extra_subject_tags": extra,
            "files": files,
            "problems": problems,
        }

    async def save_slot_rules(self, set_id: int, slots: list[dict], extra_tags: list[str]) -> dict:
        row = await self._require(set_id)
        if row.status == "archived":
            raise HTTPException(status_code=409, detail="Archived sets cannot be edited")
        from .slot_rules import apply_overrides, normalize_extra_tag

        cleaned_tags = []
        bad_tags = []
        for tag in extra_tags:
            cleaned = normalize_extra_tag(str(tag))
            if cleaned is None:
                bad_tags.append(str(tag))
            elif cleaned not in cleaned_tags:
                cleaned_tags.append(cleaned)
        by_file: dict[int, list[dict]] = {}
        for item in slots:
            by_file.setdefault(int(item.get("file_id") or 0), []).append(item)
        unknown_files = []
        unknown_slots = []
        files = {item.id: item for item in row.files or []}
        for file_id, updates in by_file.items():
            target = files.get(file_id)
            if target is None or not target.blueprint:
                unknown_files.append(file_id)
                continue
            blueprint, missing = apply_overrides(target.blueprint, updates)
            blueprint["extra_subject_tags"] = cleaned_tags
            target.blueprint = blueprint
            unknown_slots.extend(missing)
        row.version = int(row.version or 1) + 1
        await self._sets.flush()
        report = await self.slot_rules(set_id)
        if unknown_files or unknown_slots or bad_tags or report["problems"]:
            if row.status == "published":
                row.status = "draft"
                row.published_at = None
        await self._sets.commit()
        report = await self.slot_rules(set_id)
        report["unknown_files"] = unknown_files
        report["unknown_slots"] = unknown_slots
        report["rejected_tags"] = bad_tags
        return report

    async def save_layer_info(self, set_id: int, file_id: int, slot_name: str, fields: dict) -> dict:
        """Admin edit of one slot's placing / rule / edit. Applies to every album made from the set."""
        from .slot_rules import layer_info_view, psd_layer_info, validate_layer_info

        row = await self._require(set_id)
        target = next((item for item in row.files or [] if item.id == file_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Template file not found")
        blueprint = dict(target.blueprint or {})
        slot = next((item for item in blueprint.get("slots") or [] if item.get("slot_name") == slot_name), None)
        if slot is None:
            raise HTTPException(status_code=404, detail="Slot not found")
        overrides = dict(blueprint.get("slot_layer_info_overrides") or {})
        if fields.get("reset"):
            overrides.pop(slot_name, None)
        else:
            base = psd_layer_info(slot, row.event_slug).get("base_name") or ""
            info = validate_layer_info(fields, base_name=base, event=row.event_slug)
            if not info["valid"]:
                raise HTTPException(status_code=422, detail={"errors": info["errors"]})
            info["edited_at"] = datetime.now(timezone.utc).isoformat()
            overrides[slot_name] = info
        blueprint["slot_layer_info_overrides"] = overrides
        target.blueprint = blueprint
        row.version = int(row.version or 1) + 1
        await self._sets.commit()
        return {
            "set_id": set_id,
            "file_id": file_id,
            "slot_name": slot_name,
            "version": int(row.version or 1),
            "layer_info": layer_info_view(slot, blueprint, row.event_slug),
        }

    async def import_slot_rules(self, set_id: int, payload: bytes, content_type: str) -> dict:
        from .slot_rules import parse_rules_import

        try:
            rows, extra = parse_rules_import(payload, content_type)
        except (json.JSONDecodeError, UnicodeDecodeError, csv.Error) as exc:
            raise HTTPException(status_code=400, detail=f"Could not read the slot rules file: {exc}") from exc
        return await self.save_slot_rules(set_id, rows, extra)

    def rules_export(self, document: dict, kind: str) -> tuple[str, str]:
        from .slot_rules import rules_to_csv

        if kind == "csv":
            return rules_to_csv(document["files"]), "text/csv"
        body = {
            "set_id": document["set_id"],
            "version": document["version"],
            "extra_subject_tags": document["extra_subject_tags"],
            "slots": [
                {"file_id": file["file_id"], "filename": file["filename"], "slot_name": slot["slot_name"], **slot["effective"]}
                for file in document["files"]
                for slot in file["slots"]
            ],
        }
        return json.dumps(body, indent=2), "application/json"

    async def _require(self, set_id: int) -> TemplateSet:
        row = await self._sets.get(set_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Template set not found")
        return row

    async def _store_files(self, row: TemplateSet, files: list[tuple[str, bytes]], category: dict, start: int) -> None:
        # Slot detection is CPU and disk work: run it off the event loop (the app
        # stays responsive) and inspect up to three PSDs of a set at the same time.
        gate = asyncio.Semaphore(3)

        async def inspect(offset: int, filename: str, payload: bytes) -> dict:
            async with gate:
                return await asyncio.to_thread(
                    self._inspect, filename, payload, row.id, start + offset, category | {"template_id": f"set-{row.id}-{offset}"}
                )

        reports = await asyncio.gather(*(inspect(i, name, data) for i, (name, data) in enumerate(files)))
        for report in reports:
            await self._sets.add_file(
                TemplateSetFile(
                    set_id=row.id,
                    filename=report["filename"],
                    sort_order=report["sort_order"],
                    status=report["status"],
                    problems=report["problems"],
                    psd_path=report["psd_path"],
                    thumbnail_path=report["thumbnail_path"],
                    blueprint=report["blueprint"],
                    canvas_width=report["canvas_width"],
                    canvas_height=report["canvas_height"],
                    dpi=report["dpi"],
                    slot_count=report["slot_count"],
                )
            )

    async def _store_design(self, row: TemplateSet, design: dict, category: dict, start: int) -> None:
        from .template_design import design_to_blueprint, render_design_preview

        name = str(design.get("name") or row.name or "Template")[:80]
        folder = STORAGE_ROOT / str(row.id) / f"{start:02d}-design"
        blueprint = design_to_blueprint(design, category)
        preview = folder / "preview.png"
        render_design_preview(design, preview)
        problems = [] if blueprint["slots"] else ["The design has no slot layer. Add at least one slot."]
        await self._sets.add_file(
            TemplateSetFile(
                set_id=row.id,
                filename=f"{name}.design.json",
                sort_order=start,
                status="rejected" if problems else "accepted",
                problems=problems,
                psd_path=None,
                thumbnail_path=str(preview),
                blueprint=blueprint,
                canvas_width=blueprint["canvas"]["width"],
                canvas_height=blueprint["canvas"]["height"],
                dpi=blueprint["resolution_dpi"],
                slot_count=len(blueprint["slots"]),
            )
        )

    def _inspect(self, filename: str, payload: bytes, set_id: int, order: int, category: dict) -> dict:
        folder = STORAGE_ROOT / str(set_id) / f"{order:02d}-{Path(filename).stem}"
        psd_path = folder / Path(filename).name
        write_bytes(psd_path, payload)
        problems: list[str] = []
        blueprint: dict = {}
        try:
            blueprint = ingest_psd(psd_path, folder / "ingest", category)
        except RuntimeError as exc:
            problems.append(explain_failure(str(exc)))
        else:
            problems.extend(structural_problems(blueprint, category))
            if blueprint:
                from .slot_split import normalize_blueprint

                blueprint, _changed = normalize_blueprint(psd_path, blueprint, Path(filename).name)
        preview = folder / "preview.png"
        # The preview and the visible slot shapes (used by the verify page) are
        # independent reads of the same PSD: work them out side by side, so the
        # verify page opens instantly instead of computing shapes on first view.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            shown = pool.submit(render_spread_preview, psd_path, blueprint, preview)
            if blueprint and not problems:
                from .slot_visibility import cached_visible_paths

                pool.submit(cached_visible_paths, psd_path, blueprint)
            thumbnail = str(preview) if shown.result() else None
        canvas = blueprint.get("canvas") or {}
        return {
            "filename": Path(filename).name,
            "sort_order": order,
            "status": "rejected" if problems else "accepted",
            "problems": problems,
            "psd_path": str(psd_path),
            "thumbnail_path": thumbnail,
            "blueprint": blueprint or None,
            "canvas_width": canvas.get("width"),
            "canvas_height": canvas.get("height"),
            "dpi": blueprint.get("resolution_dpi"),
            "slot_count": len(blueprint.get("slots") or []),
        }

    def _urls(self, row: TemplateSet, *, public: bool = False) -> dict[int, str]:
        prefix = "/api/v1/template-sets" if public else "/api/v1/admin/template-sets"
        return {
            item.id: f"{prefix}/{row.id}/templates/{item.id}/thumbnail"
            for item in (row.files or [])
            if item.thumbnail_path
        }
