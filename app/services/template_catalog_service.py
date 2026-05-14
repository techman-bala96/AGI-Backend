"""In-app template catalog (AGI Template / TemplateSheet) — not ATU PSD service."""
import uuid

from fastapi import HTTPException, UploadFile

from ..models.models import Template, TemplateSheet
from ..repositories.template_layout_repository import TemplateLayoutRepository
from ..schemas.album import TemplateCreate
from ..services.storage import storage_service


class TemplateCatalogService:
    def __init__(self, templates: TemplateLayoutRepository) -> None:
        self._templates = templates

    async def create(self, payload: TemplateCreate, owner_id: int) -> Template:
        t = Template(
            event_type_id=payload.event_type_id,
            orientation=payload.orientation,
            sheet_size=payload.sheet_size,
            min_sheets=payload.min_sheets,
            max_sheets=payload.max_sheets,
            preview_image_url=payload.preview_image_url,
            template_json=payload.template_json,
            version=payload.version,
            is_public=payload.is_public,
            owner_id=owner_id,
        )
        await self._templates.add_template(t)
        await self._templates.flush()
        tj = payload.template_json or {}
        sheets_data = tj.get("sheets")
        if not sheets_data and "frames" in tj:
            sheets_data = [{"sheet_index": 0, "frames": tj["frames"]}]
        if not sheets_data:
            sheets_data = [{"sheet_index": 0, "frames": []}]
        for sh in sheets_data:
            sheet_index = sh.get("sheet_index", 0)
            frames = sh.get("frames", [])
            layout = {"frames": frames}
            ts = TemplateSheet(template_id=t.id, sheet_index=sheet_index, layout_json=layout)
            await self._templates.add_template_sheet(ts)
        await self._templates.commit()
        await self._templates.refresh(t)
        return t

    async def get(self, template_id: int) -> Template:
        t = await self._templates.get_template_by_id(template_id)
        if not t:
            raise HTTPException(status_code=404, detail="Template not found")
        return t

    async def list_sheets(self, template_id: int) -> list[TemplateSheet]:
        return await self._templates.list_sheets_ordered(template_id)

    async def list_filtered(
        self,
        event_type_id: int | None,
        orientation: str | None,
    ) -> list[Template]:
        return await self._templates.list_templates_filtered(event_type_id, orientation)

    async def import_template_image(self, file: UploadFile) -> dict:
        fn = (file.filename or "").lower()
        if not fn.endswith((".jpg", ".jpeg", ".png")):
            raise HTTPException(status_code=400, detail="JPEG or PNG file required")
        body = await file.read()
        suffix = ".png" if fn.endswith(".png") else ".jpg"
        content_type = "image/png" if suffix == ".png" else "image/jpeg"
        prefix = f"templates/imports/{uuid.uuid4().hex}"
        key = f"{prefix}/composite{suffix}"
        storage_service.s3.put_object(
            Bucket=storage_service.bucket_name,
            Key=key,
            Body=body,
            ContentType=content_type,
        )
        composite_url = storage_service.get_presigned_url(key, expires_in=3600)
        return {"composite_key": key, "composite_url": composite_url, "frames": []}
