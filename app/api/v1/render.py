"""Preview and full-resolution render. Both call the same engine."""
from __future__ import annotations

import io
import json

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from PIL import Image

from ...services.render_engine import apply_ops
from ...services.treatment import treatment_to_ops

router = APIRouter()


@router.get("/ops")
async def render_ops_schema() -> dict:
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "docs" / "render-op-schema.md"
    return {
        "version": 1,
        "document": "docs/render-op-schema.md",
        "text": path.read_text(encoding="utf-8") if path.exists() else "",
    }


@router.post("/")
async def render_image(
    image: UploadFile = File(...),
    ops: str = Form("[]"),
    treatment: str = Form(""),
    target: str = Query("preview"),
):
    if target not in {"preview", "full"}:
        raise HTTPException(status_code=400, detail="target must be preview or full")
    try:
        op_list = json.loads(ops)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="ops is not JSON") from exc
    problems: list[str] = []
    if treatment:
        from ...services.treatment import parse_treatment

        tokens = parse_treatment(treatment)
        extra, notes = treatment_to_ops(tokens)
        op_list = extra + list(op_list)
        problems.extend(notes)
    try:
        source = Image.open(io.BytesIO(await image.read())).convert("RGB")
    except Exception as exc:
        raise HTTPException(status_code=400, detail="image could not be read") from exc
    rendered, render_problems = apply_ops(source, op_list, target=target)
    problems.extend(render_problems)
    buffer = io.BytesIO()
    rendered.convert("RGB").save(buffer, "JPEG", quality=90)
    return Response(
        content=buffer.getvalue(),
        media_type="image/jpeg",
        headers={"X-Render-Problems": json.dumps(problems)},
    )
