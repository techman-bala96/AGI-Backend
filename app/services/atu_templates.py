import json
from urllib import parse, request
from urllib.error import HTTPError, URLError

from ..core.config import settings


def _json_get(url: str) -> dict | list:
    req = request.Request(url, method="GET")
    try:
        with request.urlopen(req, timeout=settings.ATU_HTTP_TIMEOUT) as resp:
            data = resp.read().decode("utf-8")
            return json.loads(data)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"ATU request failed ({exc.code}): {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"ATU service unreachable: {exc.reason}") from exc


def _orientation_to_atu(orientation: str) -> str:
    value = (orientation or "").upper()
    if value == "LANDSCAPE":
        return "Landscape"
    if value == "PORTRAIT":
        return "Portrait"
    return orientation


def list_templates(
    *,
    event_type: str,
    orientation: str | None = None,
    sheet_size: str | None = None,
    style_type: str | None = None,
    style_family: str | None = None,
    resolution_dpi: int | None = None,
    bit_depth: int | None = None,
    color_mode: str | None = None,
) -> list[dict]:
    """Fetch ATU templates. Orientation, size, dpi, bit depth, and look are forwarded."""
    query: dict[str, str] = {"event_type": event_type}
    if orientation:
        query["orientation"] = _orientation_to_atu(orientation)
    if sheet_size:
        query["sheet_size"] = sheet_size
    if style_type:
        query["style_type"] = style_type
    if style_family:
        query["style_family"] = style_family
    if resolution_dpi is not None:
        query["resolution_dpi"] = str(resolution_dpi)
    if bit_depth is not None:
        query["bit_depth"] = str(bit_depth)
    if color_mode:
        query["color_mode"] = color_mode
    qs = parse.urlencode(query)
    url = f"{settings.ATU_API_BASE_URL}/templates/?{qs}"
    result = _json_get(url)
    return result if isinstance(result, list) else []


def get_template(template_id: str) -> dict:
    url = f"{settings.ATU_API_BASE_URL}/templates/{template_id}"
    result = _json_get(url)
    return result if isinstance(result, dict) else {}
