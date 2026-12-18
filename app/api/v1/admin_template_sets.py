"""Admin upload and publishing for template sets. Designers and clients cannot call these."""
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, Response

from ...api.deps import RequireAdmin, get_template_set_service
from ...schemas.template_set import TemplateSetCreateResult, TemplateSetResponse, TemplateSetTagsUpdate
from ...services.template_set_service import TemplateSetService

router = APIRouter()


async def _payloads(files: list[UploadFile] | None, archive: UploadFile | None) -> list[tuple[str, bytes]]:
    payloads: list[tuple[str, bytes]] = []
    for item in files or []:
        payloads.append((item.filename or "template.psd", await item.read()))
    if archive is not None and archive.filename:
        payloads.append((archive.filename, await archive.read()))
    return payloads


@router.post("/", response_model=TemplateSetCreateResult)
async def create_template_set(
    _admin: RequireAdmin,
    name: str = Form(...),
    event: str = Form(...),
    look: str = Form(...),
    orientation: str = Form(...),
    size: str = Form(...),
    categories: str = Form(""),
    files: list[UploadFile] | None = File(default=None),
    archive: UploadFile | None = File(default=None),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.create(
        name=name,
        event=event,
        look=look,
        orientation=orientation,
        size=size,
        payloads=await _payloads(files, archive),
        user_id=_admin.id,
        categories=categories,
    )


@router.get("/", response_model=list[TemplateSetResponse])
async def list_template_sets(
    _admin: RequireAdmin,
    event: str | None = None,
    look: str | None = None,
    orientation: str | None = None,
    size: str | None = None,
    status: str | None = None,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.list_sets(event=event, look=look, orientation=orientation, size=size, status=status, viewer_id=_admin.id)


@router.get("/{set_id}", response_model=TemplateSetResponse)
async def get_template_set(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.get(set_id, published_only=False, viewer_id=_admin.id)


@router.get("/{set_id}/templates/{file_id}/thumbnail")
async def admin_thumbnail(
    set_id: int,
    file_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    path = await svc.thumbnail_path(set_id, file_id, published_only=False, viewer_id=_admin.id)
    return FileResponse(path, media_type="image/png")


@router.put("/{set_id}/tags", response_model=TemplateSetResponse)
async def update_template_set_tags(
    set_id: int,
    body: TemplateSetTagsUpdate,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.set_tags(set_id, event=body.event, categories=body.categories)


@router.post("/{set_id}/publish", response_model=TemplateSetResponse)
async def publish_template_set(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.set_status(set_id, "published")


@router.post("/{set_id}/unpublish", response_model=TemplateSetResponse)
async def unpublish_template_set(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.set_status(set_id, "draft")


@router.post("/{set_id}/archive", response_model=TemplateSetResponse)
async def archive_template_set(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.set_status(set_id, "archived")


@router.post("/{set_id}/templates/{file_id}", response_model=TemplateSetCreateResult)
async def replace_template(
    set_id: int,
    file_id: int,
    _admin: RequireAdmin,
    file: UploadFile = File(...),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    payload = await file.read()
    return await svc.replace_file(set_id, file_id, file.filename or "template.psd", payload)


@router.get("/{set_id}/slot-rules")
async def get_slot_rules(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    return await svc.slot_rules(set_id)


@router.put("/{set_id}/slot-rules")
async def save_slot_rules(
    set_id: int,
    request: Request,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    body = await request.json()
    return await svc.save_slot_rules(set_id, body.get("slots") or [], body.get("extra_subject_tags") or [])


@router.put("/{set_id}/templates/{file_id}/slots/{slot_name}/layer-info")
async def save_slot_layer_info(
    set_id: int,
    file_id: int,
    slot_name: str,
    request: Request,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    """Change placing / rule / edit for one slot without re-uploading the PSD. Body: {placing, rule, edit} or {reset: true}."""
    body = await request.json()
    return await svc.save_layer_info(set_id, file_id, slot_name, body if isinstance(body, dict) else {})


@router.get("/{set_id}/slot-rules.csv")
async def export_slot_rules_csv(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    document = await svc.slot_rules(set_id)
    body, media = svc.rules_export(document, "csv")
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="set-{set_id}-slot-rules.csv"'})


@router.get("/{set_id}/slot-rules.json")
async def export_slot_rules_json(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    document = await svc.slot_rules(set_id)
    body, media = svc.rules_export(document, "json")
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="set-{set_id}-slot-rules.json"'})


@router.post("/{set_id}/slot-rules/import")
async def import_slot_rules(
    set_id: int,
    _admin: RequireAdmin,
    file: UploadFile = File(...),
    svc: TemplateSetService = Depends(get_template_set_service),
):
    payload = await file.read()
    return await svc.import_slot_rules(set_id, payload, file.content_type or "")


@router.delete("/{set_id}")
async def delete_template_set(
    set_id: int,
    _admin: RequireAdmin,
    svc: TemplateSetService = Depends(get_template_set_service),
):
    await svc.delete(set_id)
    return {"deleted": set_id}
