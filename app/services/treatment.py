"""How a placed photograph should look. Separate from who or what the slot shows."""
from __future__ import annotations

import re
from typing import Any

GROUPS: dict[str, tuple[str, ...]] = {
    "color": ("color", "black_and_white", "matte_bw", "grayscale", "sepia", "duotone", "tint"),
    "temperature": ("warm", "cool"),
    "contrast": ("high_contrast", "soft"),
    "brightness": ("bright", "dark"),
    "vignette": ("vignette",),
    "border": ("border", "border_thin", "border_thick"),
}
OPACITY_RE = re.compile(r"^opacity:([01](?:\.0+)?|0?\.\d+)$")
_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


def known_tokens() -> list[str]:
    tokens = [token for group in GROUPS.values() for token in group]
    tokens.append("opacity")
    return tokens


def parse_treatment(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,+|]", value)
    elif isinstance(value, list):
        parts = []
        for item in value:
            parts.extend(re.split(r"[,+|]", str(item)))
    else:
        return []
    out = []
    for part in parts:
        token = part.strip().lower().replace(" ", "_").replace("-", "_")
        if token:
            out.append(token)
    return out


def treatment_problems(tokens: list[str], extra: list[str] | None = None) -> list[str]:
    """Plain sentences. Conflicting and unknown tokens are not dropped quietly."""
    allowed_extra = set(extra or [])
    problems = []
    seen_group: dict[str, str] = {}
    for token in tokens:
        if OPACITY_RE.match(token):
            continue
        group = next((name for name, members in GROUPS.items() if token in members), None)
        if group is None:
            if token in allowed_extra or (_TOKEN_RE.match(token) and token in allowed_extra):
                problems.append(f"Treatment '{token}' is saved but has no renderer yet.")
            else:
                problems.append(f"Treatment '{token}' is not in the vocabulary.")
            continue
        previous = seen_group.get(group)
        if previous and previous != token:
            problems.append(
                f"Treatment '{token}' conflicts with '{previous}'. Keep one {group} note."
            )
        else:
            seen_group[group] = token
    return problems


def applicable_tokens(tokens: list[str], extra: list[str] | None = None) -> list[str]:
    """Tokens that have a renderer. Conflicting later tokens are left out."""
    problems = set(treatment_problems(tokens, extra))
    blocked = set()
    for sentence in problems:
        if "conflicts with" in sentence or "not in the vocabulary" in sentence or "no renderer" in sentence:
            # The token named in quotes at the start is the one that was refused.
            start = sentence.find("'")
            end = sentence.find("'", start + 1)
            if start >= 0 and end > start:
                blocked.add(sentence[start + 1 : end])
    return [token for token in tokens if token not in blocked and (token in _all_known() or OPACITY_RE.match(token))]


def _all_known() -> set[str]:
    return {token for group in GROUPS.values() for token in group}


def treatment_to_ops(tokens: list[str], extra: list[str] | None = None) -> tuple[list[dict], list[str]]:
    problems = treatment_problems(tokens, extra)
    ops = []
    for token in applicable_tokens(tokens, extra):
        ops.extend(_ops_for(token))
    return ops, problems


def _ops_for(token: str) -> list[dict]:
    if token in {"black_and_white", "grayscale"}:
        return [{"id": f"treatment-{token}", "scope": "photo", "op": "black_and_white", "params": {"style": "neutral"}}]
    if token == "matte_bw":
        return [{"id": "treatment-matte_bw", "scope": "photo", "op": "black_and_white", "params": {"style": "matte"}}]
    if token == "sepia":
        return [{"id": "treatment-sepia", "scope": "photo", "op": "tint", "params": {"mode": "sepia"}}]
    if token == "duotone":
        return [{"id": "treatment-duotone", "scope": "photo", "op": "tint", "params": {"mode": "duotone", "rgb": [40, 70, 120]}}]
    if token == "tint":
        return [{"id": "treatment-tint", "scope": "photo", "op": "tint", "params": {"mode": "tint", "rgb": [120, 80, 40]}}]
    if token == "warm":
        return [{"id": "treatment-warm", "scope": "photo", "op": "white_balance", "params": {"temperature": 0.45}}]
    if token == "cool":
        return [{"id": "treatment-cool", "scope": "photo", "op": "white_balance", "params": {"temperature": -0.45}}]
    if token == "bright":
        return [{"id": "treatment-bright", "scope": "photo", "op": "exposure", "params": {"stops": 0.35}}]
    if token == "dark":
        return [{"id": "treatment-dark", "scope": "photo", "op": "exposure", "params": {"stops": -0.35}}]
    if token == "high_contrast":
        return [{"id": "treatment-high_contrast", "scope": "photo", "op": "contrast", "params": {"amount": 0.45}}]
    if token == "soft":
        return [{"id": "treatment-soft", "scope": "photo", "op": "contrast", "params": {"amount": -0.35}}]
    if token == "vignette":
        return [{"id": "treatment-vignette", "scope": "photo", "op": "vignette", "params": {"amount": 0.55}}]
    if token in {"border", "border_thin", "border_thick"}:
        px = {"border": 8, "border_thin": 3, "border_thick": 18}[token]
        return [{"id": f"treatment-{token}", "scope": "slot", "op": "border", "params": {"px": px, "rgb": [20, 20, 20]}}]
    matched = OPACITY_RE.match(token)
    if matched:
        return [{"id": "treatment-opacity", "scope": "slot", "op": "opacity", "params": {"amount": float(matched.group(1))}}]
    return []


def place_with_treatment(crop: dict, tokens: list[str], source_sha256: str, extra: list[str] | None = None) -> dict:
    """Record treatment after a validated placement. Does not touch the file."""
    ops, problems = treatment_to_ops(tokens, extra)
    return {
        "crop": dict(crop),
        "treatment": list(tokens),
        "ops": ops,
        "problems": problems,
        "source_sha256": source_sha256,
        "original_untouched": True,
    }
