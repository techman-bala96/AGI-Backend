"""Create, publish, and read admin template sets."""
from __future__ import annotations

import io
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
from .template_set_catalog import CategoryError, parse_category

STORAGE_ROOT = Path(__file__).resolve().parents[2] / "storage" / "template-sets"


def frames_from_blueprint(blueprint: dict) -> list[dict]:
    canvas = blueprint.get("canvas") or {}
    width = float(canvas.get("width") or 1)
    height = float(canvas.get("height") or 1)
    frames = []
    for index, slot in enumerate(blueprint.get("slots") or []):
        bbox = slot.get("bbox") or {}
        norm = slot.get("bbox_norm") or {}
        brief = slot.get("slot_brief") or {}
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
                    "must_exclude_roles": brief.get("must_exclude_roles") or [],
                    "scene_type": brief.get("scene_type"),
                    "chapter": brief.get("chapter"),
                    "shot_type": brief.get("shot_type"),
                    "mask_type": slot.get("mask_type"),
                    "source": "admin_template_set",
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
    return out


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
    ) -> TemplateSetCreateResult:
        try:
            category = parse_category(event=event, look=look, orientation=orientation, size=size)
        except CategoryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not name.strip():
            raise HTTPException(status_code=400, detail="name is required")
        files = psd_members(payloads)
        row = TemplateSet(
            name=name.strip(),
            event_slug=category["event"],
            look=category["look"],
            orientation=category["orientation"],
            sheet_size=category["size"],
            version=1,
            status="draft",
            created_by=user_id,
        )
        await self._sets.add(row)
        await self._sets.flush()
        await self._store_files(row, files, category, start=0)
        await self._sets.commit()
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
            accepted = [item for item in row.files or [] if item.status == "accepted"]
            rejected = [item for item in row.files or [] if item.status != "accepted"]
            if not accepted or rejected:
                raise HTTPException(
                    status_code=409,
                    detail="Publish requires every PSD to be accepted and at least one template",
                )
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

    async def delete(self, set_id: int) -> None:
        row = await self._require(set_id)
        if row.status == "published":
            raise HTTPException(status_code=409, detail="Unpublish the set before deleting it")
        await self._sets.delete(row)

    async def get(self, set_id: int, *, published_only: bool) -> dict:
        row = await self._sets.get(set_id)
        if row is None or (published_only and row.status != "published"):
            raise HTTPException(status_code=404, detail="Template set not found")
        return set_response(row, file_urls=self._urls(row, public=published_only)).model_dump()

    async def list_sets(self, **filters) -> list[dict]:
        rows = await self._sets.list_sets(**filters)
        return [set_response(row, file_urls=self._urls(row, public=filters.get("status") == "published")).model_dump() for row in rows]

    async def thumbnail_path(self, set_id: int, file_id: int, *, published_only: bool) -> Path:
        row = await self._sets.get(set_id)
        if row is None or (published_only and row.status != "published"):
            raise HTTPException(status_code=404, detail="Template set not found")
        target = next((item for item in row.files or [] if item.id == file_id), None)
        if target is None or not target.thumbnail_path:
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        path = Path(target.thumbnail_path)
        if not path.exists():
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        return path

    async def _require(self, set_id: int) -> TemplateSet:
        row = await self._sets.get(set_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Template set not found")
        return row

    async def _store_files(self, row: TemplateSet, files: list[tuple[str, bytes]], category: dict, start: int) -> None:
        for offset, (filename, payload) in enumerate(files):
            report = self._inspect(filename, payload, row.id, start + offset, category | {"template_id": f"set-{row.id}-{offset}"})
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
        preview = folder / "preview.png"
        thumbnail = str(preview) if render_spread_preview(psd_path, blueprint, preview) else None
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
