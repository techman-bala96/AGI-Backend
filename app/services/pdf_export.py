"""
Optional ReportLab PDF layout and PDF/X-4 output intent.
When PDF_X_OUTPUT is True, final PDF can be wrapped with PDF/X output intent.
"""
import io
from ..core.config import settings

try:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter, landscape
    from reportlab.lib.units import inch
    _REPORTLAB = True
except ImportError:
    _REPORTLAB = False


def wrap_pdf_x(pdf_bytes: bytes) -> bytes:
    """
    If PDF_X_OUTPUT is True, embed PDF/X-4 output intent (OutputIntent) in the PDF.
    For full PDF/X-4 we would need to rewrite the PDF with reportlab; here we return as-is
    and document that a full PDF/X workflow requires a dedicated library (e.g. pypdf + output intent).
    """
    if not getattr(settings, "PDF_X_OUTPUT", False):
        return pdf_bytes
    try:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(io.BytesIO(pdf_bytes))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        # PDF/X-4 output intent: set metadata
        writer.add_metadata({"/GTS_PDFXVersion": "/PDF/X-4"})
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
    except Exception:
        return pdf_bytes


def build_pdf_reportlab(pages_info: list[tuple[bytes, float, float]]) -> bytes:
    """
    Build a multi-page PDF from list of (image_bytes, width_pt, height_pt) using ReportLab.
    Fallback when Wand is not desired for layout.
    """
    if not _REPORTLAB:
        raise RuntimeError("ReportLab not installed")
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for img_blob, w_pt, h_pt in pages_info:
        from reportlab.lib.utils import ImageReader
        c.setPageSize((w_pt, h_pt))
        c.drawImage(ImageReader(io.BytesIO(img_blob)), 0, 0, width=w_pt, height=h_pt)
        c.showPage()
    c.save()
    out = buf.getvalue()
    return wrap_pdf_x(out)
