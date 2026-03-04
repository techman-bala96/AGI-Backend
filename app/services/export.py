"""
Render & Export: 16-bit pipeline, 300 DPI TIFF/PDF, S3 output.
Uses Slot x_pct, width_pct, etc.; album.background_config, album.album_size (inches); Wand 16-bit.
"""
from wand.image import Image as WandImage
from wand.color import Color
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from ..models.models import Album, Sheet, Slot, Image as DBImage, RenderJob
from .storage import storage_service
from .color_icc import apply_icc_to_tiff_blob
from .pdf_export import wrap_pdf_x
from ..core.config import settings
import io
import re


def _parse_album_size_inches(album_size: str | None, orientation: str) -> tuple[float, float]:
    """
    Parse album_size string (e.g. "8x10", "8.5x11", "12x12") to (width_in, height_in).
    orientation is used when album_size is missing: LANDSCAPE -> (10, 8), PORTRAIT -> (8, 10).
    """
    if not album_size or not album_size.strip():
        return (10.0, 8.0) if (orientation or "").upper() == "LANDSCAPE" else (8.0, 10.0)
    s = album_size.strip()
    m = re.match(r"^([\d.]+)\s*[x×]\s*([\d.]+)$", s, re.IGNORECASE)
    if not m:
        return (10.0, 8.0) if (orientation or "").upper() == "LANDSCAPE" else (8.0, 10.0)
    w = float(m.group(1))
    h = float(m.group(2))
    if w <= 0 or h <= 0:
        return (10.0, 8.0) if (orientation or "").upper() == "LANDSCAPE" else (8.0, 10.0)
    return (w, h)

def _slot_adjustments(slot) -> dict:
    """Merge edit_params and filter_data for export (brightness, contrast, saturation, temperature, etc.)."""
    out = {}
    for src in (slot.edit_params, slot.filter_data):
        if not src:
            continue
        for k in ("brightness", "contrast", "saturation", "temperature", "shadows", "highlights", "vignette"):
            if k in src and src[k] is not None:
                out[k] = src[k]
    return out


class ExportService:
    DPI = 300

    @staticmethod
    def _apply_slot_adjustments(img, slot):
        adj = _slot_adjustments(slot)
        if not adj:
            return
        if "brightness" in adj:
            img.modulate(brightness=float(adj["brightness"]) * 100)
        if "saturation" in adj:
            img.modulate(saturation=float(adj["saturation"]) * 100)
        if "temperature" in adj:
            # Hue shift: warm = positive, cool = negative (Wand hue 0-200 = 0-360°)
            img.modulate(hue=(100 + float(adj["temperature"]) * 0.5) % 200)
        if "contrast" in adj:
            img.contrast_stretch(black_point=0.0, white_point=float(adj["contrast"]))

    @staticmethod
    def _sheet_background(album, sheet):
        bg = album.background_config or {}
        overrides = bg.get("per_sheet_overrides") or {}
        sheet_bg = overrides.get(sheet.order) or overrides.get(str(sheet.order))
        if sheet_bg:
            return sheet_bg.get("rgb") or sheet_bg.get("hex") or sheet.background_rgb
        return bg.get("global_default_rgb") or bg.get("global_default_hex") or sheet.background_rgb or "white"

    @staticmethod
    def _slot_geometry(slot, target_w, target_h):
        x_pct = (slot.x_pct or 0) / 100.0
        y_pct = (slot.y_pct or 0) / 100.0
        w_pct = (slot.width_pct or 100) / 100.0
        h_pct = (slot.height_pct or 100) / 100.0
        return (
            int(x_pct * target_w),
            int(y_pct * target_h),
            int(w_pct * target_w),
            int(h_pct * target_h),
        )

    @staticmethod
    async def render_album_pdf(album_id: int, db):
        album_result = await db.execute(select(Album).where(Album.id == album_id))
        album = album_result.scalar_one()
        sheet_result = await db.execute(
            select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order)
        )
        sheets = sheet_result.scalars().all()
        orientation = (album.orientation or "LANDSCAPE").upper()
        page_w_in, page_h_in = _parse_album_size_inches(getattr(album, "album_size", None), orientation)
        target_w = int(page_w_in * ExportService.DPI)
        target_h = int(page_h_in * ExportService.DPI)
        pdf_pages = []
        for sheet in sheets:
            bg = ExportService._sheet_background(album, sheet)
            with WandImage(width=target_w, height=target_h, background=Color(bg)) as canvas:
                canvas.depth = 16 if (album.bit_depth or 8) > 8 else 8
                sorted_slots = sorted(sheet.slots, key=lambda s: (s.z_index or 0))
                for slot in sorted_slots:
                    if not slot.image_id:
                        continue
                    img_result = await db.execute(select(DBImage).where(DBImage.id == slot.image_id))
                    db_img = img_result.scalar_one()
                    response = storage_service.s3.get_object(Bucket=storage_service.bucket_name, Key=db_img.storage_path)
                    img_data = response["Body"].read()
                    with WandImage(blob=img_data) as img:
                        ExportService._apply_slot_adjustments(img, slot)
                        if slot.crop_data and "crop_region" in slot.crop_data:
                            c = slot.crop_data["crop_region"]
                            img.crop(
                                left=int(c[0] * img.width),
                                top=int(c[1] * img.height),
                                width=int(c[2] * img.width),
                                height=int(c[3] * img.height),
                            )
                        slot_x, slot_y, slot_w_px, slot_h_px = ExportService._slot_geometry(slot, target_w, target_h)
                        cd = slot.crop_data or {}
                        scale = float(cd.get("scale", 1.0))
                        off_x = int((cd.get("offset_x") or 0) * slot_w_px)
                        off_y = int((cd.get("offset_y") or 0) * slot_h_px)
                        img.resize(int(slot_w_px * scale), int(slot_h_px * scale))
                        if slot.rotation:
                            img.rotate(slot.rotation)
                        canvas.composite(img, left=slot_x + off_x, top=slot_y + off_y)
                    if slot.freehand_path:
                        from wand.drawing import Drawing
                        with Drawing() as draw:
                            draw.stroke_color = Color("black")
                            draw.stroke_width = 2 * (ExportService.DPI / 72)
                            draw.fill_color = Color("transparent")
                            points = slot.freehand_path
                            if len(points) > 1:
                                for i in range(len(points) - 1):
                                    p1, p2 = points[i], points[i + 1]
                                    x1 = int((p1.get("x", 0) / 100.0) * target_w)
                                    y1 = int((p1.get("y", 0) / 100.0) * target_h)
                                    x2 = int((p2.get("x", 0) / 100.0) * target_w)
                                    y2 = int((p2.get("y", 0) / 100.0) * target_h)
                                    draw.line((x1, y1), (x2, y2))
                                draw(canvas)
                pdf_pages.append(canvas.make_blob(format="pdf"))
        return f"Successfully rendered {len(pdf_pages)} pages at {ExportService.DPI} DPI (16-bit)"

    @staticmethod
    def render_album_to_s3_sync(album_id: int, job_id: int):
        """
        Synchronous render for Celery: load album/sheets/slots from DB, render to TIFF + PDF, upload to S3, update RenderJob.
        """
        from ..db.session import AsyncSessionLocal
        import asyncio
        from datetime import datetime

        async def _run():
            async with AsyncSessionLocal() as db:
                album_result = await db.execute(select(Album).where(Album.id == album_id))
                album = album_result.scalar_one_or_none()
                if not album:
                    return None, "Album not found"
                job_result = await db.execute(select(RenderJob).where(RenderJob.id == job_id))
                job = job_result.scalar_one_or_none()
                if not job:
                    return None, "RenderJob not found"
                job.status = "RUNNING"
                job.started_at = datetime.utcnow()
                await db.commit()

                sheet_result = await db.execute(
                    select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order)
                )
                sheets = sheet_result.scalars().all()
                orientation = (album.orientation or "LANDSCAPE").upper()
                page_w_in, page_h_in = _parse_album_size_inches(getattr(album, "album_size", None), orientation)
                target_w = int(page_w_in * ExportService.DPI)
                target_h = int(page_h_in * ExportService.DPI)
                tiff_urls = []
                for idx, sheet in enumerate(sheets):
                    bg = ExportService._sheet_background(album, sheet)
                    with WandImage(width=target_w, height=target_h, background=Color(bg)) as canvas:
                        canvas.depth = 16 if (album.bit_depth or 8) > 8 else 8
                        sorted_slots = sorted(sheet.slots, key=lambda s: (s.z_index or 0))
                        for slot in sorted_slots:
                            if not slot.image_id:
                                continue
                            img_result = await db.execute(select(DBImage).where(DBImage.id == slot.image_id))
                            db_img = img_result.scalar_one()
                            response = storage_service.s3.get_object(
                                Bucket=storage_service.bucket_name, Key=db_img.storage_path
                            )
                            img_data = response["Body"].read()
                            with WandImage(blob=img_data) as img:
                                ExportService._apply_slot_adjustments(img, slot)
                                if slot.crop_data and "crop_region" in slot.crop_data:
                                    c = slot.crop_data["crop_region"]
                                    img.crop(
                                        left=int(c[0] * img.width),
                                        top=int(c[1] * img.height),
                                        width=int(c[2] * img.width),
                                        height=int(c[3] * img.height),
                                    )
                                slot_x, slot_y, slot_w_px, slot_h_px = ExportService._slot_geometry(
                                    slot, target_w, target_h
                                )
                                cd = slot.crop_data or {}
                                scale = float(cd.get("scale", 1.0))
                                off_x = int((cd.get("offset_x") or 0) * slot_w_px)
                                off_y = int((cd.get("offset_y") or 0) * slot_h_px)
                                img.resize(int(slot_w_px * scale), int(slot_h_px * scale))
                                if slot.rotation:
                                    img.rotate(slot.rotation)
                                canvas.composite(img, left=slot_x + off_x, top=slot_y + off_y)
                        tiff_blob = canvas.make_blob(format="tiff")
                    tiff_blob = apply_icc_to_tiff_blob(tiff_blob, getattr(settings, "OUTPUT_ICC_PROFILE_PATH", None))
                    tiff_key = storage_service.key_render(album_id, job_id, f"sheet_{idx + 1}.tiff")
                    storage_service.s3.put_object(
                        Bucket=storage_service.bucket_name,
                        Key=tiff_key,
                        Body=tiff_blob,
                        ContentType="image/tiff",
                    )
                    tiff_urls.append(storage_service.get_presigned_url(tiff_key, expires_in=86400 * 7))

                pdf_pages = []
                for sheet in sheets:
                    bg = ExportService._sheet_background(album, sheet)
                    with WandImage(width=target_w, height=target_h, background=Color(bg)) as canvas:
                        canvas.depth = 16 if (album.bit_depth or 8) > 8 else 8
                        for slot in sorted(sheet.slots, key=lambda s: (s.z_index or 0)):
                            if not slot.image_id:
                                continue
                            img_result = await db.execute(select(DBImage).where(DBImage.id == slot.image_id))
                            db_img = img_result.scalar_one()
                            resp = storage_service.s3.get_object(Bucket=storage_service.bucket_name, Key=db_img.storage_path)
                            with WandImage(blob=resp["Body"].read()) as img:
                                ExportService._apply_slot_adjustments(img, slot)
                                if slot.crop_data and "crop_region" in slot.crop_data:
                                    c = slot.crop_data["crop_region"]
                                    img.crop(left=int(c[0]*img.width), top=int(c[1]*img.height), width=int(c[2]*img.width), height=int(c[3]*img.height))
                                slot_x, slot_y, slot_w, slot_h = ExportService._slot_geometry(slot, target_w, target_h)
                                cd = slot.crop_data or {}
                                scale = float(cd.get("scale", 1.0))
                                off_x = int((cd.get("offset_x") or 0) * slot_w)
                                off_y = int((cd.get("offset_y") or 0) * slot_h)
                                img.resize(int(slot_w * scale), int(slot_h * scale))
                                if slot.rotation:
                                    img.rotate(slot.rotation)
                                canvas.composite(img, left=slot_x + off_x, top=slot_y + off_y)
                        pdf_pages.append(canvas.make_blob(format="pdf"))
                combined = io.BytesIO()
                if pdf_pages:
                    with WandImage() as container:
                        for page_blob in pdf_pages:
                            with WandImage(blob=page_blob) as p:
                                container.sequence.append(p)
                        combined.write(container.make_blob(format="pdf"))
                else:
                    with WandImage(width=target_w, height=target_h, background=Color("white")) as empty:
                        combined.write(empty.make_blob(format="pdf"))
                pdf_bytes = combined.getvalue()
                pdf_bytes = wrap_pdf_x(pdf_bytes)  # PDF/X-4 output intent when PDF_X_OUTPUT=True
                pdf_key = storage_service.key_render(album_id, job_id, "album.pdf")
                storage_service.s3.put_object(
                    Bucket=storage_service.bucket_name,
                    Key=pdf_key,
                    Body=pdf_bytes,
                    ContentType="application/pdf",
                )
                pdf_url = storage_service.get_presigned_url(pdf_key, expires_in=86400 * 7)

                job.status = "COMPLETED"
                job.output_pdf_url = pdf_url
                job.output_tiff_urls = tiff_urls
                job.finished_at = datetime.utcnow()
                album.status = "READY"
                await db.commit()
                return job_id, None

        try:
            return asyncio.get_event_loop().run_until_complete(_run())
        except Exception as e:
            return None, str(e)


export_service = ExportService()
