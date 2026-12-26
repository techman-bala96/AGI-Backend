"""Canonical people for each Album Generation Intelligence event.

Keys match the face registry and the role packs. Tamil names are the words a
Tamil studio uses for that person; the English label is what the Slot rules
step shows.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogRole:
    key: str
    label: str
    tamil: str
    group: str
    album_required: bool = False


def _role(
    key: str,
    label: str,
    tamil: str,
    group: str,
    *,
    album_required: bool = False,
) -> CatalogRole:
    return CatalogRole(key, label, tamil, group, album_required)


ROLE_REGISTRY: dict[str, tuple[CatalogRole, ...]] = {
    "wedding": (
        _role("bride", "Bride", "மணமகள்", "principal", album_required=True),
        _role("groom", "Groom", "மணமகன்", "principal", album_required=True),
        _role("bride_mother", "Bride's mother", "மணப்பெண்ணின் அம்மா", "parents"),
        _role("bride_father", "Bride's father", "மணப்பெண்ணின் அப்பா", "parents"),
        _role("groom_mother", "Groom's mother", "மணமகனின் அம்மா", "parents"),
        _role("groom_father", "Groom's father", "மணமகனின் அப்பா", "parents"),
        _role("bride_sister", "Bride's sister", "மணப்பெண்ணின் சகோதரி", "siblings"),
        _role("bride_brother", "Bride's brother", "மணப்பெண்ணின் சகோதரன்", "siblings"),
        _role("groom_sister", "Groom's sister", "மணமகனின் சகோதரி", "siblings"),
        _role("groom_brother", "Groom's brother", "மணமகனின் சகோதரன்", "siblings"),
        _role("bride_grandmother", "Bride's grandmother", "மணப்பெண் பாட்டி", "elders"),
        _role("bride_grandfather", "Bride's grandfather", "மணப்பெண் பாட்டன்", "elders"),
        _role("groom_grandmother", "Groom's grandmother", "மணமகன் பாட்டி", "elders"),
        _role("groom_grandfather", "Groom's grandfather", "மணமகன் பாட்டன்", "elders"),
        _role("priest", "Priest", "குருக்கள்", "ritual"),
        _role("friend", "Friend", "நண்பர்", "friends"),
    ),
    "reception": (
        _role("bride", "Bride", "மணமகள்", "principal", album_required=True),
        _role("groom", "Groom", "மணமகன்", "principal", album_required=True),
        _role("host", "Host", "விருந்தோம்புபவர்", "hosts"),
        _role("hostess", "Hostess", "விருந்தோம்புபவர்", "hosts"),
        _role("emcee", "Emcee", "நிகழ்ச்சியாளர்", "stage"),
        _role("bride_father", "Bride's father", "மணப்பெண்ணின் அப்பா", "parents"),
        _role("bride_mother", "Bride's mother", "மணப்பெண்ணின் அம்மா", "parents"),
        _role("groom_father", "Groom's father", "மணமகனின் அப்பா", "parents"),
        _role("groom_mother", "Groom's mother", "மணமகனின் அம்மா", "parents"),
        _role("vip_guest", "VIP guest", "சிறப்பு விருந்தினர்", "friends"),
        _role("friend_group", "Friends", "நண்பர்கள்", "friends"),
        _role("cake_cut_participant", "Cake helper", "கேக் உதவியாளர்", "stage"),
    ),
    "engagement": (
        _role("bride", "Bride-to-be", "பெண்", "principal", album_required=True),
        _role("groom", "Groom-to-be", "ஆண்", "principal", album_required=True),
        _role("bride_father", "Bride's father", "பெண்ணின் தந்தை", "parents"),
        _role("bride_mother", "Bride's mother", "பெண்ணின் தாய்", "parents"),
        _role("bride_sister", "Bride's sister", "பெண்ணின் சகோதரி", "siblings"),
        _role("groom_father", "Groom's father", "மணமகனின் தந்தை", "parents"),
        _role("groom_mother", "Groom's mother", "மணமகனின் தாய்", "parents"),
        _role("groom_brother", "Groom's brother", "மணமகனின் சகோதரன்", "siblings"),
        _role("priest", "Priest / elder", "குருக்கள்", "ritual"),
        _role("thamboolam_helper", "Thamboolam helper", "தாம்பூலம் கொடுப்பவர்", "ritual"),
        _role("friend", "Friend", "நண்பர்", "friends"),
        _role("host", "Host", "விருந்தோம்புபவர்", "hosts"),
        _role("ring_exchange_pair", "Ring exchange pair", "மோதிர ஆள்", "principal"),
    ),
    "baby_shower": (
        _role("expectant_mother", "Expectant mother", "கர்ப்பிணி", "principal", album_required=True),
        _role("partner", "Partner", "கணவர்", "principal"),
        _role("mother_of_expectant", "Mother", "அம்மா", "parents"),
        _role("father_of_expectant", "Father", "அப்பா", "parents"),
        _role("mother_in_law", "Mother-in-law", "மாமியார்", "parents"),
        _role("sister_of_expectant", "Sister", "சகோதரி", "siblings"),
        _role("aunt", "Aunt", "அத்தை", "elders"),
        _role("grandmother", "Grandmother", "பாட்டி", "elders"),
        _role("friend_of_mother", "Friend", "நண்பர்", "friends"),
        _role("hostess_of_shower", "Hostess", "விருந்தோம்புபவர்", "hosts"),
        _role("gift_table_lead", "Gift helper", "பரிசு உதவியாளர்", "friends"),
    ),
    "valaikappu": (
        _role("expectant_mother", "Expectant mother", "கர்ப்பிணி", "principal", album_required=True),
        _role("partner", "Partner", "கணவர்", "principal"),
        _role("bangle_ritual_lead", "Bangle ritual lead", "வளையல் கட்டுபவர்", "ritual"),
        _role("mother_in_law", "Mother-in-law", "மாமியார்", "parents"),
        _role("mother_of_expectant", "Mother", "அம்மா", "parents"),
        _role("father_of_expectant", "Father", "அப்பா", "parents"),
        _role("grandmother", "Grandmother", "பாட்டி", "elders"),
        _role("aunt", "Aunt", "அத்தை", "elders"),
        _role("priest", "Priest", "குருக்கள்", "ritual"),
        _role("friend_of_mother", "Friend", "நண்பர்", "friends"),
    ),
    "birthday": (
        _role("birthday_person", "Birthday person", "பிறந்தநாள் நட்சத்திரம்", "principal", album_required=True),
        _role("mother", "Mother", "அம்மா", "parents"),
        _role("father", "Father", "அப்பா", "parents"),
        _role("sibling", "Sibling", "உடன்பிறப்பு", "siblings"),
        _role("grandmother", "Grandmother", "பாட்டி", "elders"),
        _role("grandfather", "Grandfather", "பாட்டன்", "elders"),
        _role("best_friend", "Best friend", "நெருங்கிய நண்பர்", "friends"),
        _role("classmate_lead", "Friends", "நண்பர்கள்", "friends"),
        _role("cake_helper", "Cake helper", "கேக் உதவியாளர்", "friends"),
        _role("spouse", "Spouse", "துணைவர்", "principal"),
    ),
    "corporate": (
        _role("ceo", "CEO", "நிறுவனத் தலைவர்", "principal", album_required=True),
        _role("keynote_speaker", "Keynote speaker", "முக்கிய பேச்சாளர்", "principal"),
        _role("emcee", "Emcee", "நிகழ்ச்சியாளர்", "stage"),
        _role("award_recipient", "Award recipient", "விருது பெறுபவர்", "stage"),
        _role("award_presenter", "Award presenter", "விருது வழங்குபவர்", "stage"),
        _role("cxo", "Leadership", "தலைமைக் குழு", "workplace"),
        _role("board_member", "Board member", "இயக்குநர்", "workplace"),
        _role("department_head", "Department head", "துறைத் தலைவர்", "workplace"),
        _role("team_lead", "Team lead", "குழுத் தலைவர்", "workplace"),
        _role("employee", "Employee", "பணியாளர்", "workplace"),
        _role("panelist", "Panelist", "குழு உறுப்பினர்", "stage"),
        _role("client_vip", "Client", "வாடிக்கையாளர்", "friends"),
        _role("partner_rep", "Partner", "கூட்டாளர்", "friends"),
        _role("attendee", "Attendee", "பங்கேற்பாளர்", "friends"),
    ),
    "maternity": (
        _role("expectant_mother", "Expectant mother", "கர்ப்பிணி", "principal", album_required=True),
        _role("partner", "Partner", "கணவர்", "principal"),
        _role("toddler_sibling", "Toddler sibling", "சிறு குழந்தை", "siblings"),
        _role("grandmother", "Grandmother", "பாட்டி", "elders"),
    ),
    "retirement": (
        _role("retiree", "Retiree", "ஓய்வு பெறுபவர்", "principal", album_required=True),
        _role("spouse", "Spouse", "துணைவர்", "principal"),
        _role("children", "Children", "பிள்ளைகள்", "siblings"),
        _role("grandchildren", "Grandchildren", "பேரக்குழந்தைகள்", "elders"),
        _role("award_presenter", "Award presenter", "விருது வழங்குபவர்", "workplace"),
        _role("ceo", "CEO", "நிறுவனத் தலைவர்", "workplace"),
        _role("close_colleagues", "Colleagues", "சகாக்கள்", "workplace"),
        _role("manager", "Manager", "மேலாளர்", "workplace"),
        _role("team_lead", "Team lead", "குழுத் தலைவர்", "workplace"),
        _role("emcee", "Emcee", "நிகழ்ச்சியாளர்", "stage"),
        _role("guest_of_honour", "Guest of honour", "சிறப்பு விருந்தினர்", "friends"),
    ),
    "upanayanam": (
        _role("vatu", "Vatu (the boy)", "வத்து", "principal", album_required=True),
        _role("father", "Father", "தந்தை", "principal", album_required=True),
        _role("mother", "Mother", "தாய்", "principal", album_required=True),
        _role("priest", "Priest / guru", "ஆசார்யர்", "ritual"),
        _role("paternal_grandfather", "Paternal grandfather", "தந்தைவழி பாட்டன்", "elders"),
        _role("uncle", "Uncle", "மாமா", "elders"),
        _role("maternal_grandfather", "Maternal grandfather", "தாய்வழி பாட்டன்", "elders"),
        _role("maternal_grandmother", "Maternal grandmother", "தாய்வழி பாட்டி", "elders"),
        _role("sibling", "Sibling", "உடன்பிறப்பு", "siblings"),
        _role("relative", "Relative", "உறவினர்", "friends"),
    ),
    "housewarming": (
        _role("homeowner_a", "Homeowner", "வீட்டு உரிமையாளர்", "principal", album_required=True),
        _role("homeowner_b", "Spouse", "துணைவர்", "principal", album_required=True),
        _role("priest", "Priest", "குருக்கள்", "ritual"),
        _role("parents", "Parents", "பெற்றோர்", "parents"),
        _role("children", "Children", "பிள்ளைகள்", "siblings"),
        _role("elder", "Elder", "மூத்தவர்", "elders"),
        _role("vip_relative", "Relative", "உறவினர்", "friends"),
        _role("first_guest", "First guest", "முதல் விருந்தினர்", "friends"),
        _role("neighbour", "Neighbour", "அண்டை வீட்டார்", "friends"),
    ),
    "anniversary": (
        _role("spouse_a", "Spouse", "துணைவர்", "principal", album_required=True),
        _role("spouse_b", "Spouse", "துணைவி", "principal", album_required=True),
        _role("children", "Children", "பிள்ளைகள்", "siblings"),
        _role("grandchildren", "Grandchildren", "பேரக்குழந்தைகள்", "elders"),
        _role("parents_of_couple", "Parents", "பெற்றோர்", "parents"),
        _role("close_friend", "Friends", "நண்பர்கள்", "friends"),
        _role("priest", "Priest", "குருக்கள்", "ritual"),
    ),
    "annaprasanam": (
        _role("infant", "Baby", "குழந்தை", "principal", album_required=True),
        _role("mother", "Mother", "தாய்", "principal", album_required=True),
        _role("father", "Father", "தந்தை", "principal", album_required=True),
        _role("maternal_grandparents", "Maternal grandparents", "தாய்வழி பாட்டன் பாட்டி", "elders"),
        _role("paternal_grandparents", "Paternal grandparents", "தந்தைவழி பாட்டன் பாட்டி", "elders"),
        _role("naming_elder", "Elder who offers rice", "அன்னமிடும் மூத்தவர்", "ritual"),
        _role("priest", "Priest", "குருக்கள்", "ritual"),
        _role("sibling", "Sibling", "உடன்பிறப்பு", "siblings"),
        _role("aunt", "Aunt", "அத்தை", "elders"),
        _role("uncle", "Uncle", "மாமா", "elders"),
    ),
}

CHAPTER_LABELS = {
    "cover": "Cover",
    "getting_ready": "Getting ready",
    "janavasam": "Janavasam",
    "maalai": "Maalai maatral",
    "oonjal": "Oonjal",
    "muhurtham": "Muhurtham",
    "thaali": "Thaali",
    "nalangu": "Nalangu",
    "family_groups": "Family",
    "family": "Family",
    "couple_portraits": "Couple portrait",
    "couple": "Couple",
    "decor": "Décor",
    "entrance": "Entrance",
    "stage": "Stage",
    "cake": "Cake",
    "first_dance": "First dance",
    "guest_line": "Guest line",
    "candid": "Candid",
    "welcome": "Welcome",
    "ring": "Ring exchange",
    "thamboolam": "Thamboolam",
    "blessing": "Blessing",
    "hero": "Hero",
    "maternal": "Family",
    "friends": "Friends",
    "gifts": "Gifts",
    "games": "Games",
    "bangle": "Bangles",
    "women": "Women elders",
    "partner": "Partner",
    "ritual": "Ritual",
    "keynote": "Keynote",
    "award": "Award",
    "leadership": "Leadership",
    "team": "Team",
    "networking": "Networking",
    "brand": "Brand",
    "studio": "Studio",
    "outdoor": "Outdoor",
    "silhouette": "Silhouette",
    "detail": "Detail",
    "felicitation": "Felicitation",
    "workplace": "Workplace",
    "speech": "Speech",
    "group": "Group",
    "prep": "Preparation",
    "feast": "Feast",
    "puja": "Puja",
    "home": "Home",
    "guests": "Guests",
    "celebration": "Celebration",
    "feeding": "First rice",
}

SHOT_LABELS = {
    "portrait": "Portrait",
    "candid": "Candid",
    "ritual": "Ritual moment",
    "detail": "Detail",
}


def roles_for(event_key: str) -> tuple[CatalogRole, ...]:
    return ROLE_REGISTRY[event_key]


def role_by_key(event_key: str) -> dict[str, CatalogRole]:
    return {role.key: role for role in roles_for(event_key)}


def role_public(event_key: str, key: str) -> dict[str, str]:
    found = role_by_key(event_key).get(key)
    if found is None:
        label = key.replace("_", " ").title()
        return {"key": key, "label": label, "tamil": "", "group": "other"}
    return {"key": found.key, "label": found.label, "tamil": found.tamil, "group": found.group}


def roles_allowed(event_key: str, must_include: list[str]) -> list[str]:
    """Required people, plus others from the same family group who may also appear."""
    if not must_include:
        return []
    catalog = role_by_key(event_key)
    groups = {catalog[key].group for key in must_include if key in catalog}
    allowed: list[str] = []
    seen: set[str] = set()
    for key in must_include:
        if key not in seen:
            allowed.append(key)
            seen.add(key)
    for role in roles_for(event_key):
        if role.group in groups and role.key not in seen:
            allowed.append(role.key)
            seen.add(role.key)
    return allowed


def human_slot_label(event_key: str, chapter: str | None, role_keys: list[str], shot_type: str) -> str:
    """Readable slot name. Never a raw id such as slot-s00-cover-cover-couple-hero."""
    people = [role_public(event_key, key)["label"] for key in role_keys]
    if not people:
        who = "Décor"
    elif len(people) == 1:
        who = people[0]
    elif len(people) == 2:
        who = f"{people[0]} and {people[1]}"
    else:
        who = ", ".join(people[:-1]) + f" and {people[-1]}"
    place = CHAPTER_LABELS.get(chapter or "", (chapter or "Spread").replace("_", " ").title())
    shot = SHOT_LABELS.get(shot_type, shot_type.replace("_", " ").title())
    return f"{place} — {who} ({shot})"
