"""Write the event shot taxonomy from chapter order and each event's face registry.

The birthday cake slot is not special-cased. A ritual or cake chapter requires the
first role in that event's pack and leaves the other roles optional.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.role_pack_seed import ROLE_PACKS, SHARED_ROLES

CHAPTERS: dict[str, list[tuple]] = {
    "wedding": [
        ("venue", "Venue entrance, the building only", "building", ["building"]),
        ("vilakku", "Flowers and the vilakku", "ritual_item", ["vilakku", "flowers"]),
        ("welcome", "Welcome with thambalam and sandal paste", "ritual_item", ["thambalam", "sandalwood", "kumkum"]),
        ("mandap", "The wedding mandap", "decor", ["mandap"]),
        ("bride_arrival", "Bride arrival", "person", []),
        ("groom_arrival", "Groom arrival", "person", []),
        ("first_rituals", "First rituals", "ritual", []),
        ("kanya_vara", "Kanya and vara pooja", "ritual", []),
        ("muhurtham", "Muhurtham", "couple", []),
        ("thaali", "Thaali kattuthal", "ritual_item", ["thaali"]),
        ("metti", "Metti", "ritual_item", ["metti"]),
        ("kalasam", "Coconut and kalasam", "ritual_item", ["coconut", "kalasam"]),
        ("saptapadi", "Saptapadi", "ritual", []),
        ("blessings", "Family blessings", "group", []),
        ("portraits", "Formal portraits", "person", []),
        ("candids", "Couple candids", "couple", []),
        ("sendoff", "Send-off", "couple", []),
    ],
    "reception": [
        ("hall", "Reception hall, empty stage", "decor", ["stage"]),
        ("entrance", "Couple entrance", "couple", []),
        ("stage", "Stage portrait", "couple", []),
        ("bride", "Bride on the reception day", "person", []),
        ("groom", "Groom on the reception day", "person", []),
        ("cake", "Cake cutting", "ritual", ["cake"]),
        ("dance", "First dance", "couple", []),
        ("family", "Family on stage", "group", []),
        ("friends", "Friends", "group", []),
        ("emcee", "Emcee", "person", []),
        ("sendoff", "Send-off", "couple", []),
    ],
    "engagement": [
        ("decor", "Flowers and rings", "ritual_item", ["rings", "flowers"]),
        ("welcome", "Family welcome", "group", []),
        ("bride", "Bride-to-be", "person", []),
        ("groom", "Groom-to-be", "person", []),
        ("rings", "Ring exchange", "ritual", ["rings"]),
        ("couple", "Engagement portrait", "couple", []),
        ("blessing", "Elders' blessing", "group", []),
        ("candids", "Candid walk", "couple", []),
    ],
    "baby_shower": [
        ("decor", "Balloons, gifts and cake", "decor", ["balloons", "cake"]),
        ("welcome", "Mother arrives", "person", []),
        ("couple", "Mother and partner", "couple", []),
        ("games", "Shower games", "group", []),
        ("gifts", "Gifts", "group", []),
        ("family", "Maternal family", "group", []),
        ("portrait", "Mother portrait", "person", []),
        ("candids", "Candid moments", "couple", []),
    ],
    "valaikappu": [
        ("bangles", "Bangle tray", "ritual_item", ["bangles"]),
        ("seating", "Mother seated for the ritual", "person", []),
        ("tying", "Bangles being tied", "ritual", ["bangles"]),
        ("women", "Women of the family", "group", []),
        ("partner", "Partner joins", "couple", []),
        ("blessing", "Elders' blessing", "group", []),
        ("portrait", "Mother with bangles", "person", []),
        ("close", "Close portrait", "person", []),
    ],
    "birthday": [
        ("decor", "Balloons and cake table", "decor", ["balloons", "cake"]),
        ("arrival", "Birthday person arrives", "person", []),
        ("family", "Family", "group", []),
        ("cake", "Cake cutting", "ritual", ["cake"]),
        ("friends", "Friends", "group", []),
        ("portrait", "Portrait", "person", []),
        ("games", "Party candids", "group", []),
        ("close", "Closing portrait", "person", []),
    ],
    "corporate": [
        ("stage", "Empty conference stage", "decor", ["conference_room"]),
        ("arrival", "Guests arrive", "group", []),
        ("keynote", "Keynote", "person", []),
        ("leadership", "Leadership", "person", []),
        ("award", "Award", "couple", []),
        ("team", "Team photograph", "group", []),
        ("panel", "Panel", "group", []),
        ("close", "Closing remarks", "person", []),
    ],
    "maternity": [
        ("studio", "Studio set, gown and flowers", "decor", ["flowers"]),
        ("portrait", "Mother portrait", "person", []),
        ("couple", "Mother and partner", "couple", []),
        ("detail", "Belly and hands", "person", []),
        ("walk", "Outdoor walk", "couple", []),
        ("family", "With family", "group", []),
        ("close", "Closing portrait", "person", []),
    ],
    "retirement": [
        ("decor", "Plaque and flowers", "decor", ["plaque", "flowers"]),
        ("arrival", "Retiree arrives", "person", []),
        ("speech", "Speech", "person", []),
        ("honour", "Felicitation", "ritual", []),
        ("spouse", "With spouse", "couple", []),
        ("colleagues", "Colleagues", "group", []),
        ("portrait", "Portrait", "person", []),
        ("close", "Send-off", "person", []),
    ],
    "upanayanam": [
        ("preparations", "Thread, lamp and flowers", "ritual_item", ["sacred_thread", "vilakku", "flowers"]),
        ("vatu", "The vatu", "person", []),
        ("parents", "With mother and father", "group", []),
        ("guru", "The priest and the boy", "ritual", []),
        ("thread", "The thread ceremony", "ritual", ["sacred_thread"]),
        ("blessing", "Blessings", "group", []),
        ("feast", "Relatives", "group", []),
        ("portrait", "Closing portrait", "person", []),
    ],
    "housewarming": [
        ("kolam", "Kolam and lamp at the door", "decor", ["kolam", "vilakku"]),
        ("entrance", "Homeowners at the entrance", "couple", []),
        ("puja", "Grihapravesam", "ritual", []),
        ("family", "Family in the new home", "group", []),
        ("guests", "Guests", "group", []),
        ("elder", "Elder", "person", []),
        ("rooms", "The rooms", "decor", []),
        ("close", "Closing at the door", "couple", []),
    ],
    "anniversary": [
        ("decor", "Cake and flowers", "decor", ["cake", "flowers"]),
        ("couple", "The couple", "couple", []),
        ("portrait_a", "First spouse", "person", []),
        ("portrait_b", "Second spouse", "person", []),
        ("family", "Family", "group", []),
        ("friends", "Friends", "group", []),
        ("dance", "Dance", "couple", []),
        ("close", "Closing portrait", "person", []),
    ],
    "annaprasanam": [
        ("preparations", "The rice for the first feeding", "ritual_item", ["rice_bowl"]),
        ("baby", "The baby", "person", []),
        ("parents", "Baby with mother and father", "group", []),
        ("feeding", "First rice", "ritual", ["rice_bowl"]),
        ("grandparents", "Grandparents", "group", []),
        ("blessing", "Blessing", "group", []),
        ("family", "The family", "group", []),
        ("close", "Closing portrait", "person", []),
    ],
}

SHOT_TYPES = {
    "group_photo": {"label": "Group photo", "min_faces": 3, "cues": ["group", "family", "people"]},
    "couple_portrait": {"label": "Couple portrait", "min_faces": 2, "max_faces": 2, "cues": ["couple"]},
    "portrait": {"label": "Portrait", "min_faces": 1, "max_faces": 1, "cues": ["portrait"]},
    "cake_cutting": {"label": "Cake cutting", "min_faces": 1, "subject_tags": ["cake"], "cues": ["cake"]},
    "thaali_tying": {"label": "Mangalsutra or thaali tying", "min_faces": 1, "subject_tags": ["thaali"], "cues": ["thaali"]},
    "ring_exchange": {"label": "Ring exchange", "min_faces": 1, "subject_tags": ["rings"], "cues": ["rings", "ring"]},
    "kolam_vilakku": {"label": "Kolam or vilakku lighting", "min_faces": 0, "subject_tags": ["vilakku"], "cues": ["vilakku", "kolam", "lamp"]},
    "ritual_shot": {"label": "Ritual shot", "min_faces": 1, "cues": ["ritual", "ceremony", "priest"]},
    "venue": {"label": "Venue", "min_faces": 0, "max_faces": 0, "subject_tags": ["building"], "cues": ["building", "venue", "hall", "stage"]},
    "details_props": {"label": "Details and props", "min_faces": 0, "max_faces": 0, "cues": ["detail", "prop", "flowers", "bangles"]},
    "candid": {"label": "Candid", "min_faces": 1, "cues": ["candid", "walk", "dance"]},
    "sea_ship": {"label": "Sea or ship", "min_faces": 0, "cues": ["sea", "ship", "boat", "ocean"]},
    "ear_piercing": {"label": "Ear piercing", "min_faces": 1, "cues": ["piercing", "ear"]},
    "nag_kattura": {"label": "Nag kattura", "min_faces": 1, "cues": ["naga", "snake"]},
}


def shot_for(content: str, subjects: list[str], key: str) -> str:
    tags = set(subjects)
    if "cake" in tags or key == "cake":
        return "cake_cutting"
    if "thaali" in tags or key == "thaali":
        return "thaali_tying"
    if "rings" in tags or key == "rings":
        return "ring_exchange"
    if "vilakku" in tags or "kolam" in tags or key in {"vilakku", "kolam"}:
        return "kolam_vilakku"
    if content == "building" or key in {"venue", "hall"}:
        return "venue"
    if content in {"decor", "ritual_item"}:
        return "details_props"
    if "candid" in key or key in {"dance", "walk", "games"}:
        return "candid"
    if content == "couple":
        return "couple_portrait"
    if content == "group":
        return "group_photo"
    if content == "ritual":
        return "ritual_shot"
    if content == "person":
        return "portrait"
    return "details_props"


def pack_for(event: str) -> list[dict]:
    for pack in ROLE_PACKS:
        slugs = {item.replace("-", "_") for item in pack.get("event_type_slugs") or []}
        if event in slugs or pack.get("slug") == event:
            principals = [role for role in pack["roles"] if not role.get("exclude")]
            shared = [role for role in SHARED_ROLES if not role.get("exclude")]
            return principals + [role for role in shared if role["key"] not in {item["key"] for item in principals}]
    return []


def split_roles(shot: str, roles: list[dict]) -> tuple[list[str], list[str]]:
    keys = [role["key"] for role in roles]
    spec = SHOT_TYPES[shot]
    if spec.get("max_faces") == 0:
        return [], keys
    if shot == "couple_portrait":
        return keys[:2], keys[2:]
    if not keys:
        return [], []
    return keys[:1], keys[1:]


def build() -> dict:
    events = {}
    for event, chapters in CHAPTERS.items():
        roles = pack_for(event)
        rows = []
        for order, (key, label, content, subjects) in enumerate(chapters, start=1):
            shot = shot_for(content, subjects, key)
            required, optional = split_roles(shot, roles)
            rows.append(
                {
                    "order": order,
                    "chapter": key,
                    "label": label,
                    "shot_type": shot,
                    "required_roles": required,
                    "optional_roles": optional,
                    "subject_tags": subjects,
                }
            )
        events[event] = {"chapters": rows}
    return {"version": 1, "extendable": True, "shot_types": SHOT_TYPES, "events": events}


def to_markdown(data: dict) -> str:
    lines = [
        "# Event shot taxonomy",
        "",
        "Each slot has two rules. The shot type is the kind of photograph. The required roles are the people who must be in it. Optional roles may stand with them. A photograph that is the wrong scene, or that lacks a required person, is not placed.",
        "",
        "The lists below are the defaults. An admin can change shot type, required roles, optional roles, and subject tags per slot in Slot rules, and can add a shot type that is not in this file. The matcher reads the slot, not a birthday-only exception.",
        "",
        "Shot types in the vocabulary include group photo, couple portrait, portrait, cake cutting, thaali tying, ring exchange, kolam or vilakku, ritual shot, venue, details and props, candid, sea or ship, ear piercing, and nag kattura. An event uses a shot type only when one of its chapters maps to it.",
        "",
    ]
    for event, body in data["events"].items():
        lines.append(f"## {event}")
        lines.append("")
        lines.append("| Order | Chapter | Shot type | Required roles | Optional roles | Subject tags |")
        lines.append("|---|---|---|---|---|---|")
        for row in body["chapters"]:
            lines.append(
                "| {order} | {chapter} | {shot_type} | {required} | {optional} | {tags} |".format(
                    order=row["order"],
                    chapter=row["chapter"],
                    shot_type=row["shot_type"],
                    required=", ".join(row["required_roles"]) or "—",
                    optional=", ".join(row["optional_roles"][:8]) + ("…" if len(row["optional_roles"]) > 8 else "") or "—",
                    tags=", ".join(row["subject_tags"]) or "—",
                )
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    data = build()
    data_path = ROOT / "app" / "data" / "event_shot_taxonomy.json"
    data_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (ROOT / "docs" / "event-shot-taxonomy.md").write_text(to_markdown(data), encoding="utf-8")
    birthday_cake = next(row for row in data["events"]["birthday"]["chapters"] if row["chapter"] == "cake")
    assert birthday_cake["required_roles"] == ["birthday_person"]
    assert "mother" in birthday_cake["optional_roles"]
    print(f"events {len(data['events'])} shot types {len(data['shot_types'])}")


if __name__ == "__main__":
    main()
