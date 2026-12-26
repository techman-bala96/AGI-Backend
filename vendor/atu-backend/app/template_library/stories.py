"""Chapter order for each event, used as the album's narrative.

Template index walks the list. A spread takes a short run of chapters so the
pages of an album read in ceremony order, and neighbouring slots are different
kinds of picture.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chapter:
    key: str
    label: str
    content_type: str  # building, decor, ritual_item, person, couple, group, ritual
    # Every object chapter names the subjects the photograph must actually contain.
    subjects: tuple[str, ...] = ()


def _c(key: str, label: str, content_type: str, subjects: tuple[str, ...] = ()) -> Chapter:
    return Chapter(key, label, content_type, tuple(subjects))


STORIES: dict[str, tuple[Chapter, ...]] = {
    "wedding": (
        _c("venue", "Venue entrance, the building only", "building", ("building",)),
        _c("vilakku", "Flowers and the vilakku", "ritual_item", ("vilakku", "flowers")),
        _c("welcome", "Welcome with thambalam and sandal paste", "ritual_item", ("thambalam", "sandalwood", "kumkum")),
        _c("mandap", "The wedding mandap", "decor", ("mandap",)),
        _c("bride_arrival", "Bride arrival", "person"),
        _c("groom_arrival", "Groom arrival, mappillai azhaippu", "person"),
        _c("first_rituals", "First rituals", "ritual"),
        _c("kanya_vara", "Kanya and vara pooja", "ritual"),
        _c("muhurtham", "Muhurtham", "couple"),
        _c("thaali", "Thaali kattuthal", "ritual_item", ("thaali",)),
        _c("metti", "Metti", "ritual_item", ("metti",)),
        _c("kalasam", "Coconut and kalasam", "ritual_item", ("coconut", "kalasam")),
        _c("saptapadi", "Saptapadi and ammi midhithal", "ritual"),
        _c("blessings", "Family blessings", "group"),
        _c("portraits", "Formal portraits", "person"),
        _c("candids", "Couple candids", "couple"),
        _c("sendoff", "Send-off", "couple"),
    ),
    "reception": (
        _c("hall", "Reception hall, empty stage", "decor", ("stage",)),
        _c("entrance", "Couple entrance", "couple"),
        _c("stage", "Stage portrait", "couple"),
        _c("bride", "Bride on the reception day", "person"),
        _c("groom", "Groom on the reception day", "person"),
        _c("cake", "Cake cutting", "ritual"),
        _c("dance", "First dance", "couple"),
        _c("family", "Family on stage", "group"),
        _c("friends", "Friends", "group"),
        _c("emcee", "Emcee", "person"),
        _c("sendoff", "Send-off", "couple"),
    ),
    "engagement": (
        _c("decor", "Flowers and rings", "ritual_item", ("rings", "flowers")),
        _c("welcome", "Family welcome", "group"),
        _c("bride", "Bride-to-be", "person"),
        _c("groom", "Groom-to-be", "person"),
        _c("rings", "Ring exchange", "ritual"),
        _c("couple", "Engagement portrait", "couple"),
        _c("blessing", "Elders' blessing", "group"),
        _c("candids", "Candid walk", "couple"),
    ),
    "baby_shower": (
        _c("decor", "Balloons, gifts and cake", "decor", ("balloons", "cake")),
        _c("welcome", "Mother arrives", "person"),
        _c("couple", "Mother and partner", "couple"),
        _c("games", "Shower games", "group"),
        _c("gifts", "Gifts", "group"),
        _c("family", "Maternal family", "group"),
        _c("portrait", "Mother portrait", "person"),
        _c("candids", "Candid moments", "couple"),
    ),
    "valaikappu": (
        _c("bangles", "Bangle tray", "ritual_item", ("bangles",)),
        _c("seating", "Mother seated for the ritual", "person"),
        _c("tying", "Bangles being tied", "ritual"),
        _c("women", "Women of the family", "group"),
        _c("partner", "Partner joins", "couple"),
        _c("blessing", "Elders' blessing", "group"),
        _c("portrait", "Mother with bangles", "person"),
        _c("close", "Close portrait", "person"),
    ),
    "birthday": (
        _c("decor", "Balloons and cake table", "decor", ("balloons", "cake")),
        _c("arrival", "Birthday person arrives", "person"),
        _c("family", "Family", "group"),
        _c("cake", "Cake cutting", "ritual"),
        _c("friends", "Friends", "group"),
        _c("portrait", "Portrait", "person"),
        _c("games", "Party candids", "group"),
        _c("close", "Closing portrait", "person"),
    ),
    "corporate": (
        _c("stage", "Empty conference stage", "decor", ("conference_room",)),
        _c("arrival", "Guests arrive", "group"),
        _c("keynote", "Keynote", "person"),
        _c("leadership", "Leadership", "person"),
        _c("award", "Award", "couple"),
        _c("team", "Team photograph", "group"),
        _c("panel", "Panel", "group"),
        _c("close", "Closing remarks", "person"),
    ),
    "maternity": (
        _c("studio", "Studio set, gown and flowers", "decor", ("flowers",)),
        _c("portrait", "Mother portrait", "person"),
        _c("couple", "Mother and partner", "couple"),
        _c("detail", "Belly and hands", "person"),
        _c("walk", "Outdoor walk", "couple"),
        _c("family", "With family", "group"),
        _c("close", "Closing portrait", "person"),
    ),
    "retirement": (
        _c("decor", "Plaque and flowers", "decor", ("plaque", "flowers")),
        _c("arrival", "Retiree arrives", "person"),
        _c("speech", "Speech", "person"),
        _c("honour", "Felicitation", "ritual"),
        _c("spouse", "With spouse", "couple"),
        _c("colleagues", "Colleagues", "group"),
        _c("portrait", "Portrait", "person"),
        _c("close", "Send-off", "person"),
    ),
    "upanayanam": (
        _c("preparations", "Thread, lamp and flowers", "ritual_item", ("sacred_thread", "vilakku", "flowers")),
        _c("vatu", "The vatu", "person"),
        _c("parents", "With mother and father", "group"),
        _c("guru", "The priest and the boy", "ritual"),
        _c("thread", "The thread ceremony", "ritual"),
        _c("blessing", "Blessings", "group"),
        _c("feast", "Relatives", "group"),
        _c("portrait", "Closing portrait", "person"),
    ),
    "housewarming": (
        _c("kolam", "Kolam and lamp at the door", "decor", ("kolam", "vilakku")),
        _c("entrance", "Homeowners at the entrance", "couple"),
        _c("puja", "Grihapravesam", "ritual"),
        _c("family", "Family in the new home", "group"),
        _c("guests", "Guests", "group"),
        _c("elder", "Elder", "person"),
        _c("rooms", "The rooms", "decor"),
        _c("close", "Closing at the door", "couple"),
    ),
    "anniversary": (
        _c("decor", "Cake and flowers", "decor", ("cake", "flowers")),
        _c("couple", "The couple", "couple"),
        _c("portrait_a", "First spouse", "person"),
        _c("portrait_b", "Second spouse", "person"),
        _c("family", "Family", "group"),
        _c("friends", "Friends", "group"),
        _c("dance", "Dance", "couple"),
        _c("close", "Closing portrait", "person"),
    ),
    "annaprasanam": (
        _c("preparations", "The rice for the first feeding", "ritual_item", ("rice_bowl",)),
        _c("baby", "The baby", "person"),
        _c("parents", "Baby with mother and father", "group"),
        _c("feeding", "First rice", "ritual"),
        _c("grandparents", "Grandparents", "group"),
        _c("blessing", "Blessing", "group"),
        _c("family", "The family", "group"),
        _c("close", "Closing portrait", "person"),
    ),
}


_CONTENT = {
    "building": "building",
    "ritual_item": "ritual_item",
    "decor": "decor",
    "detail": "decor",
    "bride": "person",
    "groom": "person",
    "solo": "person",
    "mother": "person",
    "honoree": "person",
    "leader": "person",
    "priest": "person",
    "baby": "person",
    "guest": "person",
    "couple": "couple",
    "pair": "couple",
    "family": "group",
    "group": "group",
    "ritual": "ritual",
}


def content_for(category: str, face_count: int) -> str:
    if face_count == 0 and category not in {"building", "ritual_item"}:
        return "decor"
    return _CONTENT.get(category, "person" if face_count <= 1 else "group")


def chapter_for(event: str, index: int, category: str, face_count: int, used: set[str]) -> Chapter:
    story = STORIES[event]
    wanted = content_for(category, face_count)
    start = int((index - 1) / 50 * max(1, len(story) - 1))
    for offset in range(len(story)):
        chapter = story[(start + offset) % len(story)]
        if chapter.key in used:
            continue
        if chapter.content_type == wanted:
            return chapter
    for chapter in story:
        if chapter.key not in used and chapter.content_type == wanted:
            return chapter
    return story[start % len(story)]


def spread_chapters(event: str, index: int, slot_count: int) -> list[Chapter]:
    """Walk the ceremony. Later templates continue the story instead of restarting it."""
    story = STORIES[event]
    if slot_count <= 0:
        return []
    start = int((index - 1) / 50 * max(1, len(story) - 1))
    start = min(start, max(0, len(story) - 1))
    return [story[(start + offset) % len(story)] for offset in range(slot_count)]
