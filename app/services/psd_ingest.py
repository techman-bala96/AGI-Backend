"""Run the built-in library's PSD ingest without importing it into this process.

The template service and this API both use a top-level package named ``app``.
The ingest therefore runs in a subprocess whose path points only at the template
service, and calls ``extract_psd_blueprint`` there (layer names and the AGIb block).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def atu_backend_path() -> Path | None:
    configured = os.environ.get("ATU_BACKEND_PATH", "").strip()
    candidates = [
        Path(configured) if configured else None,
        Path(__file__).resolve().parents[3] / "ATU-Backend",
        Path("/agent/repos/ATU-Backend"),
    ]
    for candidate in candidates:
        if candidate and (candidate / "app" / "blueprint.py").exists():
            return candidate
    return None


_RUNNER = r"""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from app.blueprint import extract_psd_blueprint
psd = Path(sys.argv[2])
out = Path(sys.argv[3])
preview = out / "preview.png"
blueprint_path = out / "blueprint.json"
masks = out / "masks"
masks.mkdir(parents=True, exist_ok=True)
meta = json.loads(sys.argv[4])
blueprint = extract_psd_blueprint(
    template_id=meta["template_id"],
    event_type=meta["event"],
    orientation=meta["orientation"],
    sheet_size=meta["size"],
    style_type=meta["look"],
    psd_path=psd,
    preview_path=preview,
    blueprint_path=blueprint_path,
    masks_dir=masks,
    style_family=meta["look"],
    resolution_dpi=300,
)
print(blueprint.model_dump_json())
"""


def ingest_psd(psd_path: Path, work_dir: Path, category: dict[str, str]) -> dict:
    """Return the blueprint JSON. Raises RuntimeError when the ingest cannot run."""
    root = atu_backend_path()
    if root is None:
        raise RuntimeError(
            "Template ingest is not available. Set ATU_BACKEND_PATH to the template service checkout."
        )
    work_dir.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [sys.executable, "-c", _RUNNER, str(root), str(psd_path), str(work_dir), json.dumps(category | {"template_id": work_dir.name})],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "ingest failed").strip()
        raise RuntimeError(detail[-2000:])
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Ingest returned no blueprint: {completed.stdout[-500:]}") from exc


def write_bytes(destination: Path, payload: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
