"""Wedding chapter order. Slot metadata uses the same names as the library brief."""
from __future__ import annotations

# Owner order for a wedding. Earlier chapters are placed before later ones.
WEDDING_CHAPTERS = (
    "venue_entrance",
    "welcome",
    "bride_arrival",
    "groom_arrival",
    "rituals",
    "muhurtham",
    "thaali",
    "metti",
    "blessings",
    "portraits",
    "candids",
    "send_off",
)

_WORDS = {
    "venue_entrance": ("entrance", "venue", "gate", "arch"),
    "welcome": ("welcome", "thambalam", "sandhanam", "sandal"),
    "bride_arrival": ("bride_arrival", "bride arrival"),
    "groom_arrival": ("groom_arrival", "groom arrival", "baraat"),
    "rituals": ("ritual", "kanyadaan", "oonjal"),
    "muhurtham": ("muhurtham", "muhurtha"),
    "thaali": ("thaali", "thali", "mangalsutra"),
    "metti": ("metti", "toe ring"),
    "blessings": ("blessing", "akshatai", "aashirvad"),
    "portraits": ("portrait", "couple"),
    "candids": ("candid",),
    "send_off": ("send_off", "sendoff", "vidaai", "send off"),
}


def chapter_index(name: str | None) -> int:
    if not name:
        return len(WEDDING_CHAPTERS)
    key = name.strip().lower().replace(" ", "_").replace("-", "_")
    try:
        return WEDDING_CHAPTERS.index(key)
    except ValueError:
        return len(WEDDING_CHAPTERS)


def chapter_of(filename: str | None, text: str | None = None) -> str:
    """Best chapter named in a filename or a caption. Empty when nothing matches."""
    blob = f"{filename or ''} {text or ''}".lower().replace("-", "_")
    for chapter in reversed(WEDDING_CHAPTERS):
        for word in _WORDS[chapter]:
            if word.replace(" ", "_") in blob or word in blob:
                return chapter
    return ""
