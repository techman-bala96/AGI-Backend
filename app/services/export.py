"""
Render & Export: 16-bit pipeline, 300 DPI TIFF/PDF, S3 output.
Uses Slot x_pct, width_pct, etc.; album.background_config, album.album_size (inches); Wand 16-bit.
"""
try:
    from wand.image import Image as WandImage
    from wand.color import Color
except ImportError:  # ImageMagick is optional for the API process; print PDF still has a PIL path.
    WandImage = None  # type: ignore
    Color = None  # type: ignore


def _require_wand() -> None:
    if WandImage is None or Color is None:
        raise RuntimeError("ImageMagick is not installed, so the 300 dpi Wand export cannot run.")
from ..repositories.export_repository import ExportRepository, SqlAlchemyExportRepository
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
    def _normalize_color(value: str | None) -> str:
        """Convert UI/API color values into something Wand Color() accepts.

        Frontend hexToRgb returns \"R,G,B\" (e.g. \"241,245,249\") which ImageMagick
        rejects as \"Unrecognized color string\". Prefer hex; otherwise wrap as rgb().
        """
        if not value:
            return "white"
        s = str(value).strip()
        if not s:
            return "white"
        if s.startswith("#") or s.lower().startswith("rgb") or s.lower() in ("white", "black", "transparent"):
            return s
        # "241,245,249" or "241, 245, 249"
        parts = [p.strip() for p in s.split(",")]
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            r, g, b = (max(0, min(255, int(p))) for p in parts)
            return f"rgb({r},{g},{b})"
        return s

    @staticmethod
    def _sheet_background(album, sheet):
        bg = album.background_config or {}
        overrides = bg.get("per_sheet_overrides") or {}
        sheet_bg = overrides.get(sheet.order) or overrides.get(str(sheet.order))
        if sheet_bg:
            raw = sheet_bg.get("hex") or sheet_bg.get("rgb") or sheet.background_rgb
        else:
            # Prefer hex over rgb — UI sends both and rgb is comma-separated
            raw = bg.get("global_default_hex") or bg.get("global_default_rgb") or sheet.background_rgb or "white"
        return ExportService._normalize_color(raw)

    @staticmethod
    def _slot_geometry(slot, target_w, target_h):
        x_pct = (slot.x_pct or 0) / 100.0
        y_pct = (slot.y_pct or 0) / 100.0
        w_pct = (slot.width_pct or 100) / 100.0
        h_pct = (slot.height_pct or 100) / 100.0
        x = max(0, int(x_pct * target_w))
        y = max(0, int(y_pct * target_h))
        w = max(1, int(w_pct * target_w))
        h = max(1, int(h_pct * target_h))
        # Clamp into canvas
        if x >= target_w:
            x = max(0, target_w - 1)
        if y >= target_h:
            y = max(0, target_h - 1)
        w = min(w, max(1, target_w - x))
        h = min(h, max(1, target_h - y))
        return x, y, w, h

    @staticmethod
    def _safe_crop(img, crop_region):
        """Apply normalized crop_region [x,y,w,h]; skip invalid boxes instead of failing render."""
        if not crop_region or len(crop_region) < 4:
            return
        try:
            left = int(float(crop_region[0]) * img.width)
            top = int(float(crop_region[1]) * img.height)
            width = int(float(crop_region[2]) * img.width)
            height = int(float(crop_region[3]) * img.height)
        except (TypeError, ValueError):
            return
        if width <= 0 or height <= 0:
            return
        left = max(0, min(left, img.width - 1))
        top = max(0, min(top, img.height - 1))
        width = min(width, img.width - left)
        height = min(height, img.height - top)
        if width <= 0 or height <= 0:
            return
        img.crop(left=left, top=top, width=width, height=height)

    @staticmethod
    def _composite_slot(canvas, img, slot, target_w, target_h):
        """Composite one slot image onto canvas with edits/crop; never raise on bad params."""
        ExportService._apply_slot_adjustments(img, slot)
        if slot.crop_data and "crop_region" in slot.crop_data:
            ExportService._safe_crop(img, slot.crop_data.get("crop_region"))
        slot_x, slot_y, slot_w_px, slot_h_px = ExportService._slot_geometry(slot, target_w, target_h)
        cd = slot.crop_data or {}
        scale = float(cd.get("scale", 1.0) or 1.0)
        if scale <= 0:
            scale = 1.0
        resize_w = max(1, int(slot_w_px * scale))
        resize_h = max(1, int(slot_h_px * scale))
        if cd.get("fit") == "contain" and img.width and img.height:
            # Whole photograph on the page paper: never stretched, never a person cut.
            fit = min(resize_w / img.width, resize_h / img.height)
            inner_w, inner_h = max(1, int(img.width * fit)), max(1, int(img.height * fit))
            img.resize(inner_w, inner_h)
            slot_x += (resize_w - inner_w) // 2
            slot_y += (resize_h - inner_h) // 2
        else:
            img.resize(resize_w, resize_h)
        if slot.rotation:
            try:
                img.rotate(float(slot.rotation))
            except Exception:
                pass
        off_x = int((cd.get("offset_x") or 0) * slot_w_px)
        off_y = int((cd.get("offset_y") or 0) * slot_h_px)
        canvas.composite(img, left=slot_x + off_x, top=slot_y + off_y)

    @staticmethod
    def _burn_watermark(canvas, text: str | None):
        """Tile a faint 'email · date' mark across an exported sheet (test host only)."""
        if not text or not getattr(settings, "WATERMARK_EXPORTS", False):
            return
        from wand.drawing import Drawing

        with Drawing() as draw:
            draw.font_size = max(18, int(canvas.width / 60))
            draw.fill_color = Color("rgba(128,128,128,0.18)")
            step_x = max(400, int(canvas.width / 4))
            step_y = max(300, int(canvas.height / 6))
            for y in range(step_y // 2, canvas.height, step_y):
                for x in range(0, canvas.width, step_x):
                    draw.text(x + (y // step_y % 2) * step_x // 2, y, text)
            draw(canvas)

    @staticmethod
    async def render_album_pdf(album_id: int, repo: ExportRepository):
        _require_wand()
        album = await repo.get_album(album_id)
        if not album:
            raise ValueError("Album not found")
        sheets = await repo.sheets_with_slots_for_album(album_id)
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
                    db_img = await repo.get_image(slot.image_id)
                    if not db_img:
                        continue
                    try:
                        img_data = storage_service.read_bytes(db_img.storage_path)
                    except Exception:
                        continue
                    try:
                        with WandImage(blob=img_data) as img:
                            ExportService._composite_slot(canvas, img, slot, target_w, target_h)
                    except Exception:
                        continue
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
        _require_wand()
        from ..db.session import AsyncSessionLocal
        import asyncio
        from datetime import datetime

        async def _run():
            async with AsyncSessionLocal() as db:
                repo = SqlAlchemyExportRepository(db)
                album = await repo.get_album(album_id)
                if not album:
                    return None, "Album not found"
                job = await repo.get_render_job(job_id)
                if not job:
                    return None, "RenderJob not found"
                job.status = "RUNNING"
                job.started_at = datetime.utcnow()
                await repo.commit()

                sheets = await repo.sheets_with_slots_for_album(album_id)
                orientation = (album.orientation or "LANDSCAPE").upper()
                page_w_in, page_h_in = _parse_album_size_inches(getattr(album, "album_size", None), orientation)
                target_w = int(page_w_in * ExportService.DPI)
                target_h = int(page_h_in * ExportService.DPI)
                mark = None
                if getattr(settings, "WATERMARK_EXPORTS", False) and getattr(album, "owner_id", None):
                    from sqlalchemy import select as _select
                    from ..models.models import User as _User

                    owner_email = (await db.execute(_select(_User.email).where(_User.id == album.owner_id))).scalar_one_or_none()
                    mark = f"{owner_email or 'test user'} · {datetime.utcnow():%Y-%m-%d} · confidential test build"
                tiff_urls = []
                for idx, sheet in enumerate(sheets):
                    bg = ExportService._sheet_background(album, sheet)
                    with WandImage(width=target_w, height=target_h, background=Color(bg)) as canvas:
                        canvas.depth = 16 if (album.bit_depth or 8) > 8 else 8
                        sorted_slots = sorted(sheet.slots, key=lambda s: (s.z_index or 0))
                        for slot in sorted_slots:
                            if not slot.image_id:
                                continue
                            db_img = await repo.get_image(slot.image_id)
                            if not db_img:
                                continue
                            try:
                                img_data = storage_service.read_bytes(db_img.storage_path)
                                with WandImage(blob=img_data) as img:
                                    ExportService._composite_slot(canvas, img, slot, target_w, target_h)
                            except Exception:
                                continue
                        ExportService._burn_watermark(canvas, mark)
                        tiff_blob = canvas.make_blob(format="tiff")
                    tiff_blob = apply_icc_to_tiff_blob(tiff_blob, getattr(settings, "OUTPUT_ICC_PROFILE_PATH", None))
                    tiff_key = storage_service.key_render(album_id, job_id, f"sheet_{idx + 1}.tiff")
                    storage_service.put_bytes(tiff_blob, tiff_key, "image/tiff")
                    tiff_urls.append(storage_service.get_presigned_url(tiff_key, expires_in=86400 * 7))

                pdf_pages = []
                for sheet in sheets:
                    bg = ExportService._sheet_background(album, sheet)
                    with WandImage(width=target_w, height=target_h, background=Color(bg)) as canvas:
                        canvas.depth = 16 if (album.bit_depth or 8) > 8 else 8
                        for slot in sorted(sheet.slots, key=lambda s: (s.z_index or 0)):
                            if not slot.image_id:
                                continue
                            db_img = await repo.get_image(slot.image_id)
                            if not db_img:
                                continue
                            try:
                                with WandImage(blob=storage_service.read_bytes(db_img.storage_path)) as img:
                                    ExportService._composite_slot(canvas, img, slot, target_w, target_h)
                            except Exception:
                                continue
                        ExportService._burn_watermark(canvas, mark)
                        pdf_pages.append(canvas.make_blob(format="pdf"))
                # Merge page PDFs with pypdf — empty MagickWand sequences raise
                # "wand contains no iterators" on some ImageMagick builds.
                if pdf_pages:
                    from pypdf import PdfReader, PdfWriter

                    writer = PdfWriter()
                    for page_blob in pdf_pages:
                        reader = PdfReader(io.BytesIO(page_blob))
                        for page in reader.pages:
                            writer.add_page(page)
                    combined = io.BytesIO()
                    writer.write(combined)
                    pdf_bytes = combined.getvalue()
                else:
                    with WandImage(width=target_w, height=target_h, background=Color("white")) as empty:
                        pdf_bytes = empty.make_blob(format="pdf")
                pdf_bytes = wrap_pdf_x(pdf_bytes)  # PDF/X-4 output intent when PDF_X_OUTPUT=True
                pdf_key = storage_service.key_render(album_id, job_id, "album.pdf")
                storage_service.put_bytes(pdf_bytes, pdf_key, "application/pdf")
                pdf_url = storage_service.get_presigned_url(pdf_key, expires_in=86400 * 7)

                job.status = "COMPLETED"
                job.output_pdf_url = pdf_url
                job.output_tiff_urls = tiff_urls
                job.finished_at = datetime.utcnow()
                album.status = "READY"
                await repo.commit()
                return job_id, None

        # Celery workers must not reuse a shared event loop / async engine across
        # tasks — connections stick to the loop that created them.
        from ..db.session import engine as async_engine

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(_run())
        except Exception as e:
            return None, str(e)
        finally:
            try:
                loop.run_until_complete(async_engine.dispose())
            except Exception:
                pass
            loop.close()


export_service = ExportService()
