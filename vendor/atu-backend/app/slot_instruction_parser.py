"""Parse rich per-slot briefing from PSD layer names / instruction layers.

Industry album PSDs commonly use numbered Frame/Photo placeholders and clipping
masks. ATU authors additionally encode scene + role constraints in layer names
so AGI can match without a blind fill.

Supported layer-name forms (case-insensitive):

1. Canonical ATU:
   slot-<chapter>-<scene>
   slot-reception-front-entrance__scene=entrance__roles=groom+bride__faces=2-4__pose=full_body__exclude=photographer__objects=decor

2. Pipe / colon tags (studio-friendly):
   slot-reception-front-entrance | scene:entrance | roles:groom,bride | faces:2 | Wide shot of front entrance

3. Industry aliases (detected as slots when prefixed or exact):
   Frame 01, Photo 02, PBDTPL-03  → normalized to slot-frame-01 etc.
   Rich tags may still follow after `__` or `|`.

4. Free-text instruction layers (child or sibling):
   instr-*, instruction-*, note-*, brief-*
   Text layers whose name starts with those prefixes contribute free_text.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from typing import Any


KNOWN_CHAPTERS: set[str] = {
    "wedding",
    "muhurtham",
    "reception",
    "engagement",
    "nichayathartham",
    "birthday",
    "kids_birthday",
    "maternity",
    "baby_shower",
    "valaikappu",
    "seemantham",
    "annaprasanam",
    "naming",
    "newborn",
    "retirement",
    "corporate",
    "conference",
    "award_night",
    "anniversary",
    "housewarming",
    "grihapravesam",
    "upanayanam",
    "school_annual",
    "farewell",
    "convocation",
}

SCENE_ALIASES: dict[str, str] = {
    "entrance": "entrance",
    "front-entrance": "entrance",
    "front_entrance": "entrance",
    "reception-entrance": "reception_entrance",
    "reception_entrance": "reception_entrance",
    "stage": "stage",
    "dias": "stage",
    "dais": "stage",
    "cake": "cake",
    "cake-cut": "cake",
    "cake_cut": "cake",
    "thaali": "thaali",
    "thali": "thaali",
    "mangalsutra": "thaali",
    "nalangu": "nalangu",
    "haldi": "haldi",
    "mehndi": "mehndi",
    "mehendi": "mehndi",
    "baraat": "baraat",
    "portrait": "portrait",
    "couple": "couple_portrait",
    "couple-portrait": "couple_portrait",
    "family": "family_group",
    "family-group": "family_group",
    "group": "group",
    "group-family": "family_group",
    "group_family": "family_group",
    "candid": "candid",
    "detail": "detail",
    "ritual": "ritual",
    "ceremony": "ceremony",
    "dance": "dance",
    "first-dance": "first_dance",
    "getting-ready": "getting_ready",
    "vidai": "vidai",
    "reception": "reception",
    "muhurtham": "muhurtham",
    "engagement": "engagement",
    "birthday": "birthday",
    "corporate": "corporate",
}

ROLE_ALIASES: dict[str, str] = {
    "groom": "groom",
    "bride": "bride",
    "couple": "couple",
    "host": "host",
    "hostess": "hostess",
    "emcee": "emcee",
    "anchor": "emcee",
    "birthday-person": "birthday_person",
    "birthday_person": "birthday_person",
    "birthday-child": "birthday_person",
    "birthday_child": "birthday_person",
    "mother": "mother",
    "father": "father",
    "parents": "parents",
    "guardian": "guardian",
    "bride-father": "bride_father",
    "bride_father": "bride_father",
    "bride-mother": "bride_mother",
    "bride_mother": "bride_mother",
    "groom-father": "groom_father",
    "groom_father": "groom_father",
    "groom-mother": "groom_mother",
    "groom_mother": "groom_mother",
    "family": "family",
    "vip": "vip",
    "ceo": "ceo",
    "award-recipient": "award_recipient",
    "award_recipient": "award_recipient",
    "retiree": "retiree",
    "photographer": "photographer",
    "assistant": "assistant",
    "priest": "priest",
    "friend": "friend",
    "relative": "relative",
}

REQUIREMENT_ALIASES: dict[str, str] = {
    "required": "required",
    "require": "required",
    "must": "required",
    "yes": "required",
    "optional": "optional",
    "opt": "optional",
}

SHOT_ALIASES: dict[str, str] = {
    "portrait": "portrait",
    "formal": "portrait",
    "posed": "portrait",
    "candid": "candid",
    "lifestyle": "candid",
    "ritual": "ritual",
    "ritual-moment": "ritual",
    "ritual_moment": "ritual",
    "ceremony": "ritual",
    "detail": "detail",
    "object": "detail",
    "still": "detail",
}

POSE_ALIASES: dict[str, str] = {
    "full": "full_body",
    "full-body": "full_body",
    "full_body": "full_body",
    "fullbody": "full_body",
    "half": "half_body",
    "half-body": "half_body",
    "half_body": "half_body",
    "close": "close_up",
    "close-up": "close_up",
    "close_up": "close_up",
    "closeup": "close_up",
    "portrait": "close_up",
}

INDUSTRY_SLOT_RE = re.compile(
    r"^(?:slot[-_\s]?|frame[-_\s]?|photo[-_\s]?|placeholder[-_\s]?|pbdtpl[-_\s]?)(\d+)\s*$",
    re.IGNORECASE,
)
# Photoshop default shape placeholders (Drive 15×28 packs use "Rectangle N" / "Rectangle N copy M").
SHAPE_FRAME_NAME_RE = re.compile(
    r"^(?:"
    r"rectangle|ellipse|polygon|"
    r"rounded[\s_-]*rectangle|"
    r"custom[\s_-]*shape"
    r")"
    r"(?:\s+\d+)?"
    r"(?:\s+copy(?:\s+\d+)?)?"
    r"\s*$",
    re.IGNORECASE,
)
SLOT_PREFIX_RE = re.compile(r"^slot[-_]", re.IGNORECASE)
INSTR_PREFIX_RE = re.compile(r"^(?:instr|instruction|note|brief)[-_]", re.IGNORECASE)
# Photo-candidate filter: exclude tiny accent bars under Bride/Groom labels.
DEFAULT_SHAPE_FRAME_MIN_SIDE_PX = 200
_TAG_KEYS = (
    r"scene|roles?|include|exclude|faces?|count|pose|objects?|obj|chapter|note|text|"
    r"req|requirement|shot|shot_type|optional|optional_roles|treatment"
)
KV_UNDERSCORE_RE = re.compile(
    rf"__({_TAG_KEYS})="
    r"((?:(?!__).)+?)(?=__|$|\|)",
    re.IGNORECASE,
)
KV_PIPE_RE = re.compile(
    rf"(?:^|\|)\s*({_TAG_KEYS})\s*[:=]\s*([^|]+)",
    re.IGNORECASE,
)
FACES_RANGE_RE = re.compile(r"^\s*(\d+)\s*(?:-|to|–|—)\s*(\d+)\s*$", re.IGNORECASE)
FACES_SINGLE_RE = re.compile(r"^\s*(\d+)\s*(?:\+|plus)?\s*$", re.IGNORECASE)


@dataclass
class SlotBrief:
    scene_type: str | None = None
    chapter: str | None = None
    must_include_roles: list[str] = field(default_factory=list)
    must_exclude_roles: list[str] = field(default_factory=list)
    min_faces: int | None = None
    max_faces: int | None = None
    pose_type: str | None = None
    required_objects: list[str] = field(default_factory=list)
    free_text: str | None = None
    raw_layer_name: str | None = None
    source: str = "layer_name"
    needs_briefing: bool | None = None
    requirement: str | None = None  # required | optional
    shot_type: str | None = None  # portrait | candid | ritual | detail, or a taxonomy shot type
    optional_roles: list[str] = field(default_factory=list)
    treatment: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        # Drop empty lists / Nones for compact blueprint JSON.
        out: dict[str, Any] = {}
        for key, value in data.items():
            if value is None:
                continue
            if isinstance(value, list) and not value:
                continue
            if key == "needs_briefing" and value is False:
                continue
            out[key] = value
        return out


def _norm_token(value: str) -> str:
    return re.sub(r"[_\s]+", "-", value.strip().lower())


def _split_list(value: str) -> list[str]:
    parts = re.split(r"[+,;/|]+", value)
    return [p.strip() for p in parts if p.strip()]


def _normalize_roles(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        key = _norm_token(raw)
        role = ROLE_ALIASES.get(key) or ROLE_ALIASES.get(key.replace("-", "_")) or key.replace("-", "_")
        if role not in seen:
            seen.add(role)
            out.append(role)
    return out


def _normalize_scene(value: str | None) -> str | None:
    if not value:
        return None
    key = _norm_token(value)
    return SCENE_ALIASES.get(key) or SCENE_ALIASES.get(key.replace("-", "_")) or key.replace("-", "_")


def _normalize_pose(value: str | None) -> str | None:
    if not value:
        return None
    key = _norm_token(value)
    return POSE_ALIASES.get(key) or POSE_ALIASES.get(key.replace("-", "_"))


def _normalize_requirement(value: str | None) -> str | None:
    if not value:
        return None
    key = _norm_token(value).replace("-", "_")
    return REQUIREMENT_ALIASES.get(key)


def _normalize_shot(value: str | None) -> str | None:
    if not value:
        return None
    key = _norm_token(value)
    return SHOT_ALIASES.get(key) or SHOT_ALIASES.get(key.replace("-", "_")) or key.replace("-", "_")


def _parse_faces(value: str) -> tuple[int | None, int | None]:
    text = value.strip()
    m = FACES_RANGE_RE.match(text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if lo > hi:
            lo, hi = hi, lo
        return lo, hi
    m = FACES_SINGLE_RE.match(text)
    if m:
        n = int(m.group(1))
        if text.endswith("+") or "plus" in text.lower():
            return n, None
        return n, n
    return None, None


def _humanize_slug(slug: str) -> str:
    parts = [p for p in re.split(r"[-_]+", slug) if p and p.lower() != "slot"]
    if not parts:
        return slug
    return " ".join(p.capitalize() if len(p) > 2 else p.upper() if p.isupper() else p.capitalize() for p in parts)


def is_slot_layer_name(name: str) -> bool:
    text = name.strip()
    if not text:
        return False
    if SLOT_PREFIX_RE.match(text):
        return True
    base = text.split("|", 1)[0].split("__", 1)[0].strip()
    return bool(INDUSTRY_SLOT_RE.match(base))


def is_shape_frame_layer_name(name: str) -> bool:
    """True for Photoshop shape placeholders like 'Rectangle 1 copy 4'."""
    text = name.strip()
    if not text:
        return False
    if is_slot_layer_name(text):
        return False
    base = text.split("|", 1)[0].split("__", 1)[0].strip()
    return bool(SHAPE_FRAME_NAME_RE.match(base))


def is_instruction_layer_name(name: str) -> bool:
    return bool(INSTR_PREFIX_RE.match(name.strip()))


def normalize_slot_name(name: str) -> str:
    """Stable slot_name for blueprint / AGI slot_id (strip tags, keep base)."""
    base = name.strip().split("|", 1)[0].split("__", 1)[0].strip()
    industry = INDUSTRY_SLOT_RE.match(base)
    if industry:
        return f"slot-frame-{int(industry.group(1)):02d}"
    # Keep first path segment before tags; collapse spaces.
    cleaned = re.sub(r"\s+", "-", base)
    if not SLOT_PREFIX_RE.match(cleaned):
        cleaned = f"slot-{cleaned}"
    return cleaned.lower()


def parse_shape_frame_slot(layer_name: str) -> tuple[str, None, SlotBrief]:
    """Geometry-only shape frame: never invent role/scene briefs.

    Returns empty instruction_text and a slot_brief marked needs_briefing so
    catalog ingest can detect slots from Rectangle* frames without fabricating
    who/what content that was not authored in the PSD.
    """
    raw = layer_name.strip()
    slot_name = normalize_slot_name(raw)
    brief = SlotBrief(
        raw_layer_name=raw,
        source="shape_frame",
        needs_briefing=True,
    )
    return slot_name, None, brief


def _extract_kv_pairs(name: str) -> tuple[dict[str, str], str | None]:
    pairs: dict[str, str] = {}
    for match in KV_UNDERSCORE_RE.finditer(name):
        pairs[match.group(1).lower()] = match.group(2).strip()
    for match in KV_PIPE_RE.finditer(name):
        key = match.group(1).lower()
        if key not in pairs:
            pairs[key] = match.group(2).strip()

    free: str | None = None
    if "|" in name:
        # Trailing free text: last pipe segment that is not a key:value pair.
        segments = [s.strip() for s in name.split("|") if s.strip()]
        for seg in reversed(segments[1:]):
            if re.match(
                rf"^({_TAG_KEYS})\s*[:=]",
                seg,
                re.IGNORECASE,
            ):
                continue
            free = seg
            break
    note = pairs.get("note") or pairs.get("text")
    if note:
        free = f"{free}; {note}".strip("; ") if free else note
    return pairs, free


def _chapter_scene_from_base(base_name: str) -> tuple[str | None, str | None]:
    base = base_name.split("|", 1)[0].split("__", 1)[0].strip()
    industry = INDUSTRY_SLOT_RE.match(base)
    if industry:
        return None, None
    # strip slot- prefix
    body = SLOT_PREFIX_RE.sub("", base, count=1)
    body = re.sub(r"\s+", "-", body).strip("-_")
    if not body:
        return None, None
    parts = [p for p in re.split(r"[-_]+", body) if p]
    if not parts:
        return None, None
    if len(parts) == 1:
        return None, _normalize_scene(parts[0])
    first = parts[0].lower().replace("-", "_")
    if first in KNOWN_CHAPTERS:
        scene_slug = "-".join(parts[1:])
        return first, _normalize_scene(scene_slug)
    # First token is scene vocabulary (stage, cake, …) — chapter comes from group/tag.
    return None, _normalize_scene("-".join(parts))


def parse_slot_layer_name(
    layer_name: str,
    *,
    parent_group_name: str | None = None,
    extra_free_text: str | None = None,
) -> tuple[str, str, SlotBrief]:
    """Return (normalized_slot_name, instruction_text, SlotBrief)."""
    raw = layer_name.strip()
    slot_name = normalize_slot_name(raw)
    pairs, free_from_name = _extract_kv_pairs(raw)
    chapter, scene_from_base = _chapter_scene_from_base(raw)

    if pairs.get("chapter"):
        chapter = _norm_token(pairs["chapter"]).replace("-", "_")
    elif parent_group_name:
        group = parent_group_name.strip()
        # Ignore industry group buckets like "[02] PHOTO FRAMES"
        if not re.search(r"photo\s*frames?|clipping|ornament|background|text\s*&?\s*titles?", group, re.I):
            group_body = re.sub(r"^\[\d+\]\s*", "", group).strip()
            if group_body and not is_slot_layer_name(group_body):
                chapter = chapter or _norm_token(group_body).replace("-", "_")

    scene = _normalize_scene(pairs.get("scene")) or scene_from_base

    include_roles = [
        role
        for role in _normalize_roles(
            _split_list(pairs.get("roles") or pairs.get("role") or pairs.get("include") or "")
        )
        if role != "none"
    ]
    exclude_roles = _normalize_roles(_split_list(pairs.get("exclude") or ""))
    objects = [
        _norm_token(o).replace("-", "_")
        for o in _split_list(pairs.get("objects") or pairs.get("object") or pairs.get("obj") or "")
    ]
    pose = _normalize_pose(pairs.get("pose"))
    faces_raw = pairs.get("faces") or pairs.get("face") or pairs.get("count")
    min_faces, max_faces = _parse_faces(faces_raw) if faces_raw else (None, None)
    requirement = _normalize_requirement(pairs.get("req") or pairs.get("requirement"))
    shot_type = _normalize_shot(pairs.get("shot") or pairs.get("shot_type"))
    optional_roles = _normalize_roles(_split_list(pairs.get("optional") or pairs.get("optional_roles") or ""))
    treatment = [
        _norm_token(item).replace("-", "_")
        for item in _split_list(pairs.get("treatment") or "")
    ]

    free_parts = [p for p in (free_from_name, extra_free_text) if p]
    free_text = " ".join(free_parts).strip() or None

    brief = SlotBrief(
        scene_type=scene,
        chapter=chapter,
        must_include_roles=include_roles,
        must_exclude_roles=exclude_roles,
        min_faces=min_faces,
        max_faces=max_faces,
        pose_type=pose,
        required_objects=objects,
        free_text=free_text,
        raw_layer_name=raw,
        source="layer_name",
        requirement=requirement,
        shot_type=shot_type,
        optional_roles=optional_roles,
        treatment=treatment,
    )
    instruction = compose_instruction_text(brief, fallback_slug=slot_name)
    return slot_name, instruction, brief


def compose_instruction_text(brief: SlotBrief, *, fallback_slug: str) -> str:
    if brief.free_text:
        base = brief.free_text.strip()
    else:
        bits: list[str] = []
        if brief.chapter:
            bits.append(brief.chapter.replace("_", " ").title())
        if brief.scene_type:
            bits.append(brief.scene_type.replace("_", " "))
        if not bits:
            bits.append(_humanize_slug(fallback_slug))
        base = " — ".join(bits) if len(bits) > 1 else bits[0]
        base = base[0].upper() + base[1:] if base else fallback_slug

    clauses: list[str] = [base.rstrip(".")]
    if brief.must_include_roles:
        roles = ", ".join(r.replace("_", " ") for r in brief.must_include_roles)
        clauses.append(f"include {roles}")
    if brief.must_exclude_roles:
        roles = ", ".join(r.replace("_", " ") for r in brief.must_exclude_roles)
        clauses.append(f"exclude {roles}")
    if brief.min_faces is not None or brief.max_faces is not None:
        if brief.min_faces is not None and brief.max_faces is not None:
            if brief.min_faces == brief.max_faces:
                clauses.append(f"{brief.min_faces} face(s)")
            else:
                clauses.append(f"{brief.min_faces}-{brief.max_faces} faces")
        elif brief.min_faces is not None:
            clauses.append(f"≥{brief.min_faces} faces")
        else:
            clauses.append(f"≤{brief.max_faces} faces")
    if brief.pose_type:
        clauses.append(brief.pose_type.replace("_", " "))
    if brief.requirement:
        clauses.append("required" if brief.requirement == "required" else "optional")
    if brief.shot_type:
        clauses.append("ritual moment" if brief.shot_type == "ritual" else brief.shot_type)
    if brief.required_objects:
        clauses.append("objects: " + ", ".join(brief.required_objects))
    return "; ".join(clauses) + "."


def harvest_instruction_text_from_layer(layer: Any) -> str | None:
    """Pull free text from instruction-named layers (including Type layers)."""
    name = str(getattr(layer, "name", "") or "").strip()
    if not is_instruction_layer_name(name):
        return None
    # Strip prefix → remainder may be the instruction body.
    body = INSTR_PREFIX_RE.sub("", name, count=1).strip(" -_:")
    texts: list[str] = []
    if body and body.lower() not in {"text", "note", "brief", "instruction"}:
        texts.append(body)
    # Type layers expose .text in psd-tools when kind is type.
    kind = str(getattr(layer, "kind", "") or "")
    if kind == "type":
        engine = getattr(layer, "engine_dict", None) or getattr(layer, "text", None)
        if isinstance(engine, str) and engine.strip():
            texts.append(engine.strip())
        elif hasattr(layer, "text"):
            try:
                t = layer.text
                if isinstance(t, str) and t.strip():
                    texts.append(t.strip())
            except Exception:
                pass
    merged = " ".join(dict.fromkeys(texts)).strip()
    return merged or None


def metadata_from_layer(layer: Any) -> dict[str, Any] | None:
    """Read the AGIb JSON block stored on a generated spread layer."""
    record = getattr(layer, "_record", None)
    blocks = getattr(record, "tagged_blocks", None) if record is not None else None
    if not blocks:
        return None
    for key in blocks:
        token = key if isinstance(key, (bytes, bytearray)) else getattr(key, "value", None)
        if token != b"AGIb":
            continue
        data = blocks[key].data
        if not isinstance(data, (bytes, bytearray)):
            continue
        try:
            parsed = json.loads(bytes(data).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def brief_from_metadata(payload: dict[str, Any], raw_layer_name: str) -> SlotBrief:
    """Structured brief authored inside the PSD layer, not inferred from geometry."""
    roles = _normalize_roles([str(role) for role in (payload.get("roles") or [])])
    exclude = _normalize_roles([str(role) for role in (payload.get("exclude") or [])])
    objects = [
        _norm_token(str(item)).replace("-", "_")
        for item in (payload.get("objects") or [])
        if str(item).strip()
    ]
    min_faces = payload.get("min_faces")
    max_faces = payload.get("max_faces")
    return SlotBrief(
        scene_type=_normalize_scene(payload.get("scene_type")),
        chapter=(str(payload.get("chapter")).replace("-", "_") if payload.get("chapter") else None),
        must_include_roles=roles,
        must_exclude_roles=exclude,
        min_faces=int(min_faces) if min_faces is not None else None,
        max_faces=int(max_faces) if max_faces is not None else None,
        pose_type=_normalize_pose(payload.get("pose_type")),
        required_objects=objects,
        free_text=(str(payload["instruction"]).strip() if payload.get("instruction") else None),
        raw_layer_name=raw_layer_name,
        source="layer_metadata",
        requirement=_normalize_requirement(payload.get("requirement")),
        shot_type=_normalize_shot(payload.get("shot_type")),
        optional_roles=_normalize_roles([str(role) for role in (payload.get("optional_roles") or [])]),
        treatment=[
            _norm_token(str(item)).replace("-", "_")
            for item in (payload.get("treatment") or [])
            if str(item).strip()
        ],
    )
