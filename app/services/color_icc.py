"""
Color management: sRGB -> printer ICC via Pillow ImageCms (LittleCMS).
Applied to final TIFF/PDF output when OUTPUT_ICC_PROFILE_PATH is set.
"""
import io
from pathlib import Path

try:
    from PIL import Image, ImageCms
    _PIL_ICM = True
except ImportError:
    _PIL_ICM = False


def apply_icc_to_tiff_blob(tiff_blob: bytes, output_icc_path: str | None) -> bytes:
    """
    If output_icc_path is set and Pillow ImageCms is available, convert TIFF from sRGB to output profile.
    Otherwise return tiff_blob unchanged.
    """
    if not output_icc_path or not Path(output_icc_path).exists() or not _PIL_ICM:
        return tiff_blob
    try:
        img = Image.open(io.BytesIO(tiff_blob))
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
        srgb = ImageCms.createProfile("sRGB")
        with open(output_icc_path, "rb") as f:
            out_profile = ImageCms.getOpenProfile(io.BytesIO(f.read()))
        transform = ImageCms.buildTransform(
            srgb, out_profile, img.mode, img.mode, renderingIntent=ImageCms.Intent.PERCEPTUAL
        )
        img = ImageCms.applyTransform(img, transform)
        buf = io.BytesIO()
        img.save(buf, format="TIFF", compression="tiff_lzw", dpi=(300, 300))
        return buf.getvalue()
    except Exception:
        return tiff_blob


def apply_icc_to_image_pil(pil_image: "Image.Image", output_icc_path: str | None) -> "Image.Image":
    """Apply ICC transform to a PIL Image; return new image or original if disabled."""
    if not output_icc_path or not Path(output_icc_path).exists() or not _PIL_ICM:
        return pil_image
    try:
        if pil_image.mode not in ("RGB", "RGBA"):
            pil_image = pil_image.convert("RGB")
        srgb = ImageCms.createProfile("sRGB")
        with open(output_icc_path, "rb") as f:
            out_profile = ImageCms.getOpenProfile(io.BytesIO(f.read()))
        transform = ImageCms.buildTransform(
            srgb, out_profile, pil_image.mode, pil_image.mode, renderingIntent=ImageCms.Intent.PERCEPTUAL
        )
        return ImageCms.applyTransform(pil_image, transform)
    except Exception:
        return pil_image
