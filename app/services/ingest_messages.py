"""Turn a PSD ingest failure into one sentence a designer can act on.

The API never returns a traceback, a file path, or a line number.
"""
from __future__ import annotations


def explain_failure(raw: str) -> str:
    text = (raw or "").strip()
    lower = text.lower()
    if not text:
        return "This PSD could not be read. Export it again from Photoshop as a .psd at 300 dpi and upload that file."
    if "template ingest is not available" in lower or "atu_backend_path" in lower:
        return "The template reader is not available on this server. Set ATU_BACKEND_PATH and upload the PSD again."
    if "psd-tools is not available" in lower:
        return "This server cannot open Photoshop files yet. Install the PSD reader and upload the file again."
    if "timeout" in lower or "timed out" in lower:
        return "Reading this PSD took too long. Hide unused layers, keep the print-size canvas, and upload it again."
    if _looks_unreadable(lower):
        return "This file is not a readable Photoshop PSD. Export the spread as a .psd and upload that file."
    if "no blueprint" in lower or "returned no blueprint" in lower:
        return "The PSD opened, but no slots came back. Name each slot layer, or add the AGIb block, and upload it again."
    if _looks_like_a_traceback(lower):
        return "This PSD could not be read. Export it again from Photoshop as a .psd at 300 dpi and upload that file."
    return _one_sentence(text)


def _looks_unreadable(lower: str) -> bool:
    needles = (
        "not a psd",
        "invalid psd",
        "corrupt",
        "failed to read",
        "oserror",
        "bad header",
        "could not render psd",
    )
    return any(needle in lower for needle in needles)


def _looks_like_a_traceback(lower: str) -> bool:
    return "traceback" in lower or ".py" in lower or 'file "' in lower


def _one_sentence(text: str) -> str:
    line = " ".join(text.split())
    if len(line) > 240 or _looks_like_a_traceback(line.lower()):
        return "This PSD could not be read. Export it again from Photoshop as a .psd at 300 dpi and upload that file."
    if not line.endswith("."):
        line += "."
    return line
