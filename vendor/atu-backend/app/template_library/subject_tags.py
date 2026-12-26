"""Object tags for detail slots.

Tags are produced by CLIP zero-shot (OpenCLIP ViT-B-32, OpenAI weights) and
stored in ``fixtures/spread_library/asset_tags.json``. The matcher does not
guess. A detail slot is filled only when the asset's detected tags include
every required subject.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TAGS_PATH = ROOT / "fixtures" / "spread_library" / "asset_tags.json"

# Closed vocabulary. Each tag has several prompts; the tag score is the best one.
PROMPTS: dict[str, tuple[str, ...]] = {
    "vilakku": (
        "a lit traditional South Indian brass oil lamp",
        "a kuthuvilakku with burning wicks",
        "a nilavilakku brass lamp with a flame",
    ),
    "kuthuvilakku": ("a tall standing brass kuthuvilakku lamp with a flame",),
    "nilavilakku": ("a tall Kerala nilavilakku floor lamp with a flame",),
    "flowers": (
        "fresh flowers arranged as a subject of the photograph",
        "marigold and jasmine flowers in the foreground",
    ),
    "thaali": ("a gold thaali mangalsutra necklace",),
    "rice_bowl": ("a bowl of cooked white rice",),
    "kolam": ("a white kolam rangoli drawn on the ground",),
    "cake": ("a celebration cake with frosting",),
    "rings": ("gold rings as the subject of the photograph",),
    "bangles": ("a stack of glass or metal bangles",),
    "mandap": ("a wedding mandap canopy with pillars",),
    "thambalam": ("a round brass thambalam plate holding ritual items",),
    "kumkum": ("a pile of bright red kumkum powder",),
    "sandalwood": ("a mound of beige sandalwood paste",),
    "coconut": ("a whole brown coconut",),
    "kalasam": ("a brass kalasam pot with a coconut on top",),
    "balloons": ("colorful party balloons",),
    "plaque": ("an engraved award plaque",),
    "sacred_thread": ("a coiled sacred cotton thread for a ceremony",),
    "building": ("the exterior of a building",),
    "stage": ("an empty decorated event stage",),
    "conference_room": ("a modern conference room with chairs and windows",),
    "metti": ("traditional toe rings",),
}


@lru_cache(maxsize=1)
def tag_table() -> dict[str, dict]:
    if not TAGS_PATH.exists():
        return {}
    payload = json.loads(TAGS_PATH.read_text(encoding="utf-8"))
    assets = payload.get("assets", payload)
    return assets


def detected_tags(file_name: str) -> tuple[str, ...]:
    record = tag_table().get(file_name) or {}
    tags = record.get("tags") or []
    return tuple(tags)


def covers(file_name: str, required: tuple[str, ...] | list[str]) -> bool:
    """Hard check: every required subject was detected on this file."""
    if not required:
        return True
    have = set(detected_tags(file_name))
    return all(subject in have for subject in required)


def source_of(file_name: str) -> str:
    record = tag_table().get(file_name) or {}
    return str(record.get("source") or "untagged")
