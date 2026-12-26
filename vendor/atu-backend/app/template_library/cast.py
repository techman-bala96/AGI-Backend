"""Choose one distinct sample photograph for every slot.

Slot types alternate, a photograph is used once per spread, and a photograph
is placed only when its faces and body fit that slot's shape.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from PIL import Image

from app.placement import SHAPE_MAX_FACES, fit_in_mask, primary_faces, visual_dhash_bytes, visually_same
from app.subject_detect import detect_faces_pil
from app.template_library.events import EVENT_PACKS
from app.template_library.print_spec import CONFIRMED_EVENTS, LOOKS
from app.template_library.compound import cutouts_for, fold_ratio_of
from app.template_library.spread_layouts import _PAGE_SPEC, layout_shapes, slots_touch

ROOT = Path(__file__).resolve().parents[2]
# Extra sample folders can be added with ATU_SAMPLE_DIRS (os.pathsep separated).
SAMPLE_DIRS = (
    ROOT / "fixtures" / "spread_library" / "sample_images",
    *(Path(p) for p in os.environ.get("ATU_SAMPLE_DIRS", "").split(os.pathsep) if p),
)


@dataclass(frozen=True)
class Sample:
    file: str
    category: str
    roles: tuple[str, ...]
    events: tuple[str, ...]
    scenes: tuple[tuple[str, str], ...]

    def scene_for(self, event: str) -> str | None:
        for key, scene in self.scenes:
            if key == event:
                return scene
        return None


def _scene(event: str, key: str) -> tuple[str, str]:
    return event, key


# Categories are the slot types that must not sit next to the same type.
SAMPLES: tuple[Sample, ...] = (
    Sample("fit-couple-candid.jpg", "couple", ("bride", "groom"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "muhurtham-couple"), _scene("reception", "stage-couple"), _scene("engagement", "couple"),
    )),
    Sample("fit-couple-walking.jpg", "couple", ("bride", "groom"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "couple-outdoor"), _scene("reception", "first-dance"), _scene("engagement", "cover"),
    )),
    Sample("fit-couple-portrait-headroom.jpg", "couple", ("bride", "groom"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "cover-couple"), _scene("reception", "cover"), _scene("engagement", "couple"),
    )),
    Sample("fit-bride-landscape-headroom.jpg", "bride", ("bride",), ("wedding", "reception", "engagement"), (
        _scene("wedding", "gr-bride"), _scene("reception", "bride-portrait"), _scene("engagement", "bride-portrait"),
    )),
    Sample("fit-bride-traditional.jpg", "bride", ("bride",), ("wedding", "reception", "engagement"), (
        _scene("wedding", "gr-bride"), _scene("reception", "bride-portrait"), _scene("engagement", "bride-portrait"),
    )),
    Sample("fit-groom-landscape-headroom.jpg", "groom", ("groom",), ("wedding", "reception", "engagement"), (
        _scene("wedding", "gr-groom"), _scene("reception", "groom-portrait"), _scene("engagement", "groom-portrait"),
    )),
    Sample("fit-groom-traditional.jpg", "groom", ("groom",), ("wedding", "reception", "engagement"), (
        _scene("wedding", "gr-groom"), _scene("reception", "groom-portrait"), _scene("engagement", "groom-portrait"),
    )),
    Sample("fit-couple-muhurtham.jpg", "ritual", ("bride", "groom"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "saptapadi"), _scene("reception", "cake-cut"), _scene("engagement", "thamboolam"),
    )),
    Sample("fit-friends-candid.jpg", "group", ("bride", "groom", "friend", "friend_group"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "friends-group"), _scene("reception", "friends"), _scene("engagement", "friends"),
    )),
    Sample("fit-family-group.jpg", "family", ("bride", "groom", "bride_father", "bride_mother", "groom_father", "groom_mother"), ("wedding", "reception", "engagement"), (
        _scene("wedding", "family-both-sides"), _scene("reception", "stage-family"), _scene("engagement", "family-both"),
    )),
    Sample("square-mandap-decor.jpg", "detail", (), (
        "wedding", "reception", "engagement", "housewarming", "retirement", "baby_shower", "valaikappu",
        "birthday", "corporate", "maternity", "upanayanam", "anniversary", "annaprasanam",
    ), (
        _scene("wedding", "decor-details"), _scene("reception", "decor"), _scene("engagement", "decor"),
        _scene("housewarming", "rooms"), _scene("retirement", "decor"), _scene("baby_shower", "decor"),
        _scene("valaikappu", "decor"), _scene("birthday", "decor"), _scene("corporate", "brand"),
        _scene("maternity", "detail"), _scene("upanayanam", "detail"), _scene("anniversary", "decor"),
        _scene("annaprasanam", "detail"),
    )),
    Sample("square-thaali-detail.jpg", "detail", (), (
        "wedding", "engagement", "anniversary", "baby_shower", "valaikappu", "birthday", "maternity",
        "corporate", "retirement", "upanayanam", "housewarming", "annaprasanam", "reception",
    ), (
        _scene("wedding", "decor-details"), _scene("engagement", "decor"), _scene("anniversary", "decor"),
        _scene("baby_shower", "decor"), _scene("valaikappu", "decor"), _scene("birthday", "decor"),
        _scene("maternity", "detail"), _scene("corporate", "brand"), _scene("retirement", "decor"),
        _scene("upanayanam", "detail"), _scene("housewarming", "rooms"), _scene("annaprasanam", "detail"),
        _scene("reception", "decor"),
    )),
    Sample("square-rice-bowl-detail.jpg", "detail", (), (
        "wedding", "annaprasanam", "housewarming", "maternity", "valaikappu", "birthday", "baby_shower",
        "corporate", "upanayanam", "reception", "engagement", "retirement", "anniversary",
    ), (
        _scene("wedding", "decor-details"), _scene("annaprasanam", "detail"), _scene("housewarming", "rooms"),
        _scene("maternity", "detail"), _scene("valaikappu", "decor"), _scene("birthday", "decor"),
        _scene("baby_shower", "decor"), _scene("corporate", "brand"), _scene("upanayanam", "detail"),
        _scene("reception", "decor"), _scene("engagement", "decor"), _scene("retirement", "decor"),
        _scene("anniversary", "decor"),
    )),
    Sample("fit-reception-stage.jpg", "couple", ("bride", "groom"), ("reception",), (
        _scene("reception", "stage-couple"),
    )),
    Sample("fit-emcee-one.jpg", "solo", ("emcee",), ("reception", "corporate", "retirement"), (
        _scene("reception", "emcee"), _scene("corporate", "emcee"), _scene("retirement", "speech"),
    )),
    Sample("square-engagement-rings.jpg", "detail", (), ("engagement", "wedding"), (
        _scene("engagement", "decor"), _scene("wedding", "decor-details"),
    )),
    Sample("fit-mother-maternity.jpg", "mother", ("expectant_mother",), ("baby_shower", "maternity", "valaikappu"), (
        _scene("baby_shower", "mother-hero"), _scene("maternity", "mother"), _scene("valaikappu", "hero-close"),
    )),
    Sample("fit-birthday-one-landscape.jpg", "honoree", ("birthday_person",), ("birthday",), (
        _scene("birthday", "cover"),
    )),
    Sample("fit-birthday-portrait.jpg", "honoree", ("birthday_person",), ("birthday",), (
        _scene("birthday", "honoree"),
    )),
    Sample("fit-birthday-person-portrait.jpg", "honoree", ("birthday_person",), ("birthday",), (
        _scene("birthday", "cover"),
    )),
    Sample("fit-birthday-cake.jpg", "ritual", ("birthday_person", "cake_helper"), ("birthday",), (
        _scene("birthday", "cake"),
    )),
    Sample("fit-birthday-friends.jpg", "group", ("birthday_person", "best_friend"), ("birthday",), (
        _scene("birthday", "friends"),
    )),
    Sample("fit-parents-formal.jpg", "family", ("birthday_person", "mother", "father"), ("birthday",), (
        _scene("birthday", "parents"),
    )),
    Sample("fit-corporate-stage.jpg", "group", ("ceo", "keynote_speaker", "emcee"), ("corporate",), (
        _scene("corporate", "keynote"),
    )),
    Sample("fit-corporate-team.jpg", "group", ("employee", "team_lead", "department_head", "ceo"), ("corporate", "retirement"), (
        _scene("corporate", "team"), _scene("retirement", "colleagues"),
    )),
    Sample("fit-retirement-honor.jpg", "ritual", ("retiree", "spouse", "award_presenter"), ("retirement",), (
        _scene("retirement", "award"),
    )),
    Sample("fit-upanayanam-boy.jpg", "honoree", ("vatu",), ("upanayanam",), (
        _scene("upanayanam", "vatu"),
    )),
    Sample("fit-upanayanam-family.jpg", "family", ("vatu", "father", "mother"), ("upanayanam",), (
        _scene("upanayanam", "parents"),
    )),
    Sample("fit-upanayanam-priest-boy.jpg", "ritual", ("vatu", "priest"), ("upanayanam",), (
        _scene("upanayanam", "blessing"),
    )),
    Sample("fit-upanayanam-three-landscape.jpg", "ritual", ("vatu", "priest", "father"), ("upanayanam",), (
        _scene("upanayanam", "guru"),
    )),
    Sample("fit-upanayanam-relatives.jpg", "group", ("vatu", "relative", "father", "mother"), ("upanayanam",), (
        _scene("upanayanam", "feast"),
    )),
    Sample("fit-housewarming-door.jpg", "couple", ("homeowner_a", "homeowner_b"), ("housewarming",), (
        _scene("housewarming", "entrance"),
    )),
    Sample("fit-anniversary-couple.jpg", "couple", ("spouse_a", "spouse_b"), ("anniversary",), (
        _scene("anniversary", "couple"),
    )),
    Sample("fit-annaprasanam-rice.jpg", "ritual", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "feeding"),
    )),
    Sample("fit-parents-holding-baby.jpg", "family", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "parents"),
    )),
    Sample("fit-baby-parents-landscape.jpg", "family", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "cover"),
    )),
    Sample("fit-grandparents-with-baby.jpg", "family", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "maternal"),
    )),
    Sample("fit-priest-ritual.jpg", "priest", ("priest",), ("wedding", "upanayanam", "housewarming"), (
        _scene("wedding", "priest-portrait"), _scene("upanayanam", "guru"), _scene("housewarming", "puja"),
    )),
    Sample("fit-reception-family-portrait.jpg", "family", ("bride", "groom", "bride_mother", "groom_mother"), ("reception", "engagement"), (
        _scene("reception", "stage-family"), _scene("engagement", "family-both"),
    )),
    Sample("fit-babyshower-friends-portrait.jpg", "group", ("expectant_mother", "friend_of_mother"), ("baby_shower", "valaikappu"), (
        _scene("baby_shower", "friends"), _scene("valaikappu", "friends"),
    )),
    Sample("fit-maternity-couple-portrait.jpg", "couple", ("expectant_mother", "partner"), ("maternity", "baby_shower"), (
        _scene("maternity", "couple"), _scene("baby_shower", "couple"),
    )),
    Sample("fit-retiree-portrait.jpg", "honoree", ("retiree",), ("retirement",), (
        _scene("retirement", "retiree"),
    )),
    Sample("fit-anniversary-wife-portrait.jpg", "solo", ("spouse_a",), ("anniversary",), (
        _scene("anniversary", "portrait"),
    )),
    Sample("fit-housewarming-couple-portrait.jpg", "couple", ("homeowner_a", "homeowner_b"), ("housewarming",), (
        _scene("housewarming", "entrance"),
    )),
    Sample("fit-birthday-family-portrait.jpg", "family", ("birthday_person", "mother", "father"), ("birthday",), (
        _scene("birthday", "parents"),
    )),
    Sample("fit-ceo-portrait.jpg", "leader", ("ceo",), ("corporate",), (
        _scene("corporate", "keynote"),
    )),
    Sample("fit-corporate-colleague-portrait.jpg", "guest", ("employee",), ("corporate",), (
        _scene("corporate", "colleague"),
    )),
    Sample("fit-babyshower-mother-landscape.jpg", "mother", ("expectant_mother",), ("baby_shower", "maternity", "valaikappu"), (
        _scene("baby_shower", "mother-hero"), _scene("maternity", "mother"), _scene("valaikappu", "hero-close"),
    )),
    Sample("fit-valaikappu-women-landscape.jpg", "group", ("expectant_mother", "grandmother", "aunt"), ("valaikappu", "baby_shower"), (
        _scene("valaikappu", "women"), _scene("baby_shower", "friends"),
    )),
    Sample("fit-retiree-honor-landscape.jpg", "ritual", ("retiree", "award_presenter"), ("retirement",), (
        _scene("retirement", "award"),
    )),
    Sample("fit-anniversary-couple-landscape.jpg", "couple", ("spouse_a", "spouse_b"), ("anniversary",), (
        _scene("anniversary", "couple"),
    )),
    Sample("fit-maternity-walk-landscape.jpg", "couple", ("expectant_mother", "partner"), ("maternity", "baby_shower", "valaikappu"), (
        _scene("maternity", "couple"), _scene("baby_shower", "couple"), _scene("valaikappu", "partner"),
    )),
    Sample("fit-upanayanam-parents-landscape.jpg", "family", ("vatu", "father", "mother"), ("upanayanam",), (
        _scene("upanayanam", "parents"),
    )),
    Sample("fit-annaprasanam-baby-portrait.jpg", "baby", ("infant", "mother"), ("annaprasanam",), (
        _scene("annaprasanam", "mother-baby"),
    )),
    Sample("fit-valaikappu-mother-portrait.jpg", "mother", ("expectant_mother",), ("valaikappu", "baby_shower", "maternity"), (
        _scene("valaikappu", "hero-close"), _scene("baby_shower", "mother-hero"), _scene("maternity", "mother"),
    )),
    Sample("fit-babyshower-family-landscape.jpg", "family", ("expectant_mother", "mother_of_expectant", "partner"), ("baby_shower", "valaikappu", "maternity"), (
        _scene("baby_shower", "maternal"), _scene("valaikappu", "trio"), _scene("maternity", "toddler"),
    )),
    Sample("fit-birthday-stage-landscape.jpg", "honoree", ("birthday_person",), ("birthday",), (
        _scene("birthday", "cover"),
    )),
    Sample("fit-birthday-friends-wide.jpg", "group", ("birthday_person", "best_friend"), ("birthday",), (
        _scene("birthday", "friends"),
    )),
    Sample("fit-retirement-couple-wide.jpg", "couple", ("retiree", "spouse"), ("retirement",), (
        _scene("retirement", "spouse"),
    )),
    Sample("fit-retirement-couple-portrait.jpg", "couple", ("retiree", "spouse"), ("retirement",), (
        _scene("retirement", "spouse"),
    )),
    Sample("fit-retiree-solo-wide.jpg", "honoree", ("retiree",), ("retirement",), (
        _scene("retirement", "retiree"),
    )),
    Sample("fit-retirement-guest-portrait.jpg", "guest", ("guest_of_honour",), ("retirement",), (
        _scene("retirement", "guest"),
    )),
    Sample("fit-housewarming-family-wide.jpg", "family", ("homeowner_a", "homeowner_b", "children"), ("housewarming",), (
        _scene("housewarming", "kids"),
    )),
    Sample("fit-housewarming-solo-portrait.jpg", "solo", ("homeowner_b",), ("housewarming",), (
        _scene("housewarming", "kitchen"),
    )),
    Sample("fit-housewarming-solo-wide.jpg", "solo", ("homeowner_b",), ("housewarming",), (
        _scene("housewarming", "kitchen"),
    )),
    Sample("fit-housewarming-elder-portrait.jpg", "guest", ("elder",), ("housewarming",), (
        _scene("housewarming", "elder-portrait"),
    )),
    Sample("fit-upanayanam-mother-portrait.jpg", "mother", ("mother",), ("upanayanam",), (
        _scene("upanayanam", "mother-portrait"),
    )),
    Sample("fit-anniversary-friends-wide.jpg", "group", ("spouse_a", "spouse_b", "close_friend"), ("anniversary",), (
        _scene("anniversary", "friends"),
    )),
    Sample("fit-anniversary-solo-wide.jpg", "solo", ("spouse_a",), ("anniversary",), (
        _scene("anniversary", "portrait"),
    )),
    Sample("fit-anniversary-husband-portrait.jpg", "solo", ("spouse_b",), ("anniversary",), (
        _scene("anniversary", "spouse-b"),
    )),
    Sample("fit-annaprasanam-family-wide.jpg", "family", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "parents"),
    )),
    Sample("fit-annaprasanam-baby-wide.jpg", "baby", ("infant", "mother"), ("annaprasanam",), (
        _scene("annaprasanam", "mother-baby"),
    )),
    Sample("fit-annaprasanam-grandparents-portrait.jpg", "family", ("infant", "mother", "father"), ("annaprasanam",), (
        _scene("annaprasanam", "maternal"),
    )),
    Sample("fit-corporate-pair-portrait.jpg", "pair", ("award_recipient", "award_presenter"), ("corporate",), (
        _scene("corporate", "award"),
    )),
    Sample("fit-corporate-speaker-landscape.jpg", "leader", ("ceo",), ("corporate",), (
        _scene("corporate", "keynote"),
    )),
    Sample("fit-reception-stage-decor.jpg", "detail", (), ("reception",), (_scene("reception", "decor"),)),
    Sample("fit-reception-dance-wide.jpg", "couple", ("bride", "groom"), ("reception",), (_scene("reception", "first-dance"),)),
    Sample("fit-reception-bride-portrait.jpg", "bride", ("bride",), ("reception",), (_scene("reception", "bride-portrait"),)),
    Sample("fit-reception-groom-portrait.jpg", "groom", ("groom",), ("reception",), (_scene("reception", "groom-portrait"),)),
    Sample("fit-reception-bride-wide.jpg", "bride", ("bride",), ("reception",), (_scene("reception", "bride-portrait"),)),
    Sample("fit-reception-groom-wide.jpg", "groom", ("groom",), ("reception",), (_scene("reception", "groom-portrait"),)),
    Sample("fit-reception-friends-wide.jpg", "group", ("bride", "groom", "friend_group"), ("reception",), (_scene("reception", "friends"),)),
    Sample("fit-reception-cake-wide.jpg", "ritual", ("bride", "groom"), ("reception",), (_scene("reception", "cake-cut"),)),
    Sample("fit-engagement-ring-ceremony.jpg", "ritual", ("bride", "groom"), ("engagement",), (_scene("engagement", "ring"),)),
    Sample("fit-engagement-bride-portrait.jpg", "bride", ("bride",), ("engagement",), (_scene("engagement", "bride-portrait"),)),
    Sample("fit-engagement-groom-portrait.jpg", "groom", ("groom",), ("engagement",), (_scene("engagement", "groom-portrait"),)),
    Sample("fit-engagement-bride-wide.jpg", "bride", ("bride",), ("engagement",), (_scene("engagement", "bride-portrait"),)),
    Sample("fit-engagement-groom-wide.jpg", "groom", ("groom",), ("engagement",), (_scene("engagement", "groom-portrait"),)),
    Sample("fit-engagement-walk-wide.jpg", "couple", ("bride", "groom"), ("engagement",), (_scene("engagement", "couple"),)),
    Sample("fit-engagement-family-wide.jpg", "family", ("bride", "groom", "bride_mother"), ("engagement",), (_scene("engagement", "bride-side"),)),
    Sample("fit-engagement-ring-still.jpg", "detail", (), ("engagement",), (_scene("engagement", "decor"),)),
    Sample("fit-babyshower-balloon-decor.jpg", "detail", (), ("baby_shower",), (_scene("baby_shower", "decor"),)),
    Sample("fit-valaikappu-bangle-ceremony.jpg", "ritual", ("expectant_mother",), ("valaikappu",), (_scene("valaikappu", "bangle"),)),
    Sample("fit-valaikappu-bangle-tray.jpg", "detail", (), ("valaikappu",), (_scene("valaikappu", "decor"),)),
    Sample("fit-birthday-party-decor.jpg", "detail", (), ("birthday",), (_scene("birthday", "decor"),)),
    Sample("fit-corporate-stage-decor.jpg", "detail", (), ("corporate",), (_scene("corporate", "brand"),)),
    Sample("fit-housewarming-kolam-decor.jpg", "detail", (), ("housewarming",), (_scene("housewarming", "rooms"),)),
    Sample("fit-maternity-studio-decor.jpg", "detail", (), ("maternity",), (_scene("maternity", "detail"),)),
    Sample("fit-retirement-plaque-decor.jpg", "detail", (), ("retirement",), (_scene("retirement", "decor"),)),
    Sample("fit-anniversary-cake-decor.jpg", "detail", (), ("anniversary",), (_scene("anniversary", "decor"),)),
    Sample("fit-upanayanam-thread-decor.jpg", "detail", (), ("upanayanam",), (_scene("upanayanam", "detail"),)),
    Sample("fit-wedding-venue-building.jpg", "building", (), ("wedding",), (_scene("wedding", "decor-details"),)),
    Sample("fit-wedding-thambalam-plate.jpg", "ritual_item", (), ("wedding",), (_scene("wedding", "decor-details"),)),
    Sample("fit-vilakku-flowers.jpg", "ritual_item", (), ("wedding", "upanayanam", "housewarming", "valaikappu"), (
        _scene("wedding", "decor-details"), _scene("upanayanam", "detail"),
        _scene("housewarming", "rooms"), _scene("valaikappu", "decor"),
    )),
    Sample("fit-vilakku-flowers-wide.jpg", "ritual_item", (), ("wedding", "upanayanam", "housewarming", "valaikappu"), (
        _scene("wedding", "decor-details"), _scene("upanayanam", "detail"),
        _scene("housewarming", "rooms"), _scene("valaikappu", "decor"),
    )),
    Sample("fit-kuthuvilakku.jpg", "ritual_item", (), ("wedding", "upanayanam", "housewarming"), (
        _scene("wedding", "decor-details"), _scene("upanayanam", "detail"), _scene("housewarming", "rooms"),
    )),
    Sample("fit-nilavilakku.jpg", "ritual_item", (), ("wedding", "upanayanam", "housewarming"), (
        _scene("wedding", "decor-details"), _scene("upanayanam", "detail"), _scene("housewarming", "rooms"),
    )),
    Sample("fit-coconut-kalasam.jpg", "ritual_item", (), ("wedding", "housewarming"), (
        _scene("wedding", "decor-details"), _scene("housewarming", "rooms"),
    )),
    Sample("fit-metti-still.jpg", "ritual_item", (), ("wedding",), (_scene("wedding", "decor-details"),)),
    Sample("fit-plaque-flowers.jpg", "detail", (), ("retirement",), (_scene("retirement", "decor"),)),
    Sample("fit-kolam-vilakku-2.jpg", "detail", (), ("housewarming",), (_scene("housewarming", "rooms"),)),
    Sample("fit-thread-vilakku-2.jpg", "ritual_item", (), ("upanayanam",), (_scene("upanayanam", "detail"),)),
    Sample("fit-babyshower-couple-wide.jpg", "couple", ("expectant_mother", "partner"), ("baby_shower",), (_scene("baby_shower", "couple"),)),
    Sample("fit-babyshower-friends-wide.jpg", "group", ("expectant_mother", "friend_of_mother"), ("baby_shower",), (_scene("baby_shower", "friends"),)),
    Sample("fit-valaikappu-couple-wide.jpg", "couple", ("expectant_mother", "partner"), ("valaikappu",), (_scene("valaikappu", "partner"),)),
    Sample("fit-valaikappu-mother-wide.jpg", "mother", ("expectant_mother",), ("valaikappu",), (_scene("valaikappu", "hero-close"),)),
    Sample("fit-maternity-mother-wide.jpg", "mother", ("expectant_mother",), ("maternity",), (_scene("maternity", "mother"),)),
    Sample("fit-maternity-saree-wide.jpg", "mother", ("expectant_mother",), ("maternity",), (_scene("maternity", "cover"),)),
    Sample("fit-maternity-couple-wide.jpg", "couple", ("expectant_mother", "partner"), ("maternity",), (_scene("maternity", "couple"),)),
    Sample("fit-corporate-ceo-wide.jpg", "leader", ("ceo",), ("corporate",), (_scene("corporate", "keynote"),)),
    Sample("fit-corporate-lobby-wide.jpg", "group", ("ceo", "employee", "team_lead"), ("corporate",), (_scene("corporate", "team"),)),
    Sample("fit-housewarming-guests-wide.jpg", "group", ("homeowner_a",), ("housewarming",), (_scene("housewarming", "guests"),)),
    Sample("fit-anniversary-husband-wide.jpg", "solo", ("spouse_b",), ("anniversary",), (_scene("anniversary", "spouse-b"),)),
)


# These three frames are wedding or annaprasanam stills. They must not be pasted onto other events.
EVENT_LOCK = {
    "square-mandap-decor.jpg": "wedding",
    "square-thaali-detail.jpg": "wedding",
    "square-rice-bowl-detail.jpg": "annaprasanam",
    "fit-couple-candid.jpg": "wedding",
    "fit-couple-walking.jpg": "wedding",
    "fit-couple-portrait-headroom.jpg": "wedding",
    "fit-bride-landscape-headroom.jpg": "wedding",
    "fit-bride-traditional.jpg": "wedding",
    "fit-groom-landscape-headroom.jpg": "wedding",
    "fit-groom-traditional.jpg": "wedding",
    "fit-couple-muhurtham.jpg": "wedding",
    "fit-friends-candid.jpg": "wedding",
    "fit-family-group.jpg": "wedding",
    "fit-priest-ritual.jpg": "wedding",
    "square-engagement-rings.jpg": "engagement",
    "fit-emcee-one.jpg": "corporate",
    "fit-mother-maternity.jpg": "maternity",
    "fit-babyshower-mother-landscape.jpg": "baby_shower",
    "fit-valaikappu-mother-portrait.jpg": "valaikappu",
    "fit-babyshower-friends-portrait.jpg": "baby_shower",
    "fit-valaikappu-women-landscape.jpg": "valaikappu",
    "fit-maternity-couple-portrait.jpg": "maternity",
    "fit-maternity-walk-landscape.jpg": "maternity",
    "fit-babyshower-family-landscape.jpg": "baby_shower",
    "fit-corporate-team.jpg": "corporate",
    "fit-reception-family-portrait.jpg": "reception",
}

# Traditional keeps ritual and formal portraits. Candid keeps movement and friends.
LOOK_OF = {
    "fit-couple-muhurtham.jpg": ("traditional",),
    "fit-priest-ritual.jpg": ("traditional",),
    "fit-family-group.jpg": ("traditional",),
    "fit-bride-traditional.jpg": ("traditional",),
    "fit-groom-traditional.jpg": ("traditional",),
    "fit-couple-portrait-headroom.jpg": ("traditional",),
    "square-mandap-decor.jpg": ("traditional",),
    "fit-couple-walking.jpg": ("candid",),
    "fit-couple-candid.jpg": ("candid",),
    "fit-friends-candid.jpg": ("candid",),
    "square-thaali-detail.jpg": ("candid",),
    "fit-reception-stage.jpg": ("traditional",),
    "fit-reception-family-portrait.jpg": ("traditional",),
    "fit-reception-bride-portrait.jpg": ("traditional", "candid"),
    "fit-reception-groom-portrait.jpg": ("traditional", "candid"),
    "fit-reception-bride-wide.jpg": ("traditional", "candid"),
    "fit-reception-groom-wide.jpg": ("traditional", "candid"),
    "fit-reception-dance-wide.jpg": ("candid",),
    "fit-reception-friends-wide.jpg": ("candid",),
    "fit-reception-cake-wide.jpg": ("candid",),
    "fit-engagement-ring-ceremony.jpg": ("traditional",),
    "fit-engagement-family-wide.jpg": ("traditional",),
    "fit-engagement-bride-portrait.jpg": ("traditional",),
    "fit-engagement-groom-portrait.jpg": ("traditional",),
    "fit-engagement-bride-wide.jpg": ("traditional", "candid"),
    "fit-engagement-groom-wide.jpg": ("traditional", "candid"),
    "fit-engagement-walk-wide.jpg": ("candid",),
    "fit-engagement-ring-still.jpg": ("candid",),
}


def _home_events(spec: Sample) -> tuple[str, ...]:
    locked = EVENT_LOCK.get(spec.file)
    if locked:
        return (locked,)
    return tuple(spec.events)


def _look_allows(file_name: str, look: str) -> bool:
    allowed = LOOK_OF.get(file_name, ("traditional", "candid"))
    if look == "traditional_candid":
        return True
    return look in allowed


def _find(name: str) -> Path | None:
    for folder in SAMPLE_DIRS:
        path = folder / name
        if path.exists():
            return path
    return None


def _dhash(image: Image.Image) -> int:
    small = image.convert("L").resize((9, 8), Image.Resampling.BOX)
    return visual_dhash_bytes(small.tobytes(), 9, 8)


def _face_hash(image: Image.Image, faces) -> int | None:
    """Hash of the largest face plus the hair and upper body, so two crops of one pose match."""
    if not faces:
        return None
    face = max(faces, key=lambda item: item.w * item.h)
    x0 = max(0, int(face.x - 0.6 * face.w))
    y0 = max(0, int(face.y - 0.8 * face.h))
    x1 = min(image.width, int(face.x2 + 0.6 * face.w))
    y1 = min(image.height, int(face.y2 + 2.2 * face.h))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return _dhash(image.crop((x0, y0, x1, y1)))


def _generated_samples() -> tuple[Sample, ...]:
    path = ROOT / "fixtures" / "spread_library" / "generated_manifest.json"
    if not path.exists():
        return ()
    rows = json.loads(path.read_text(encoding="utf-8"))
    specs = []
    for row in rows:
        scenes = tuple((event, row["scenes"][event]) for event in row["events"])
        specs.append(
            Sample(
                row["file"],
                row["category"],
                tuple(row.get("roles") or ()),
                tuple(row["events"]),
                scenes,
            )
        )
    return tuple(specs)


@lru_cache(maxsize=1)
def _pool() -> tuple[dict, ...]:
    loaded = []
    for spec in (*SAMPLES, *_generated_samples()):
        path = _find(spec.file)
        if path is None:
            continue
        with Image.open(path) as handle:
            image = _sharp_crop(handle.convert("RGB"))
        faces = primary_faces(detect_faces_pil(image))
        width, height = image.size
        cx, cy = width // 4, height // 4
        center = image.crop((cx, cy, cx + width // 2, cy + height // 2))
        loaded.append({
            "id": spec.file,
            "spec": spec,
            "image": image,
            "faces": faces,
            "hash": _dhash(image),
            "content_hash": _dhash(center),
            "face_hash": _face_hash(image, faces),
            "scenes": dict(spec.scenes),
            "events": _home_events(spec),
            "subject": SAME_SUBJECT.get(spec.file),
        })
    return tuple(loaded)


def _injection(seed: int, items: list[str], count: int) -> list[str]:
    pool = list(items)
    chosen: list[str] = []
    while len(chosen) < count:
        if not pool:
            pool = list(items)
        seed, index = divmod(seed, len(pool))
        chosen.append(pool.pop(index))
    return chosen


def _must_include(event: str) -> str | None:
    return {
        "wedding": "ritual",
        "reception": "couple",
        "engagement": "couple",
        "birthday": "honoree",
        "annaprasanam": "family",
        "upanayanam": "honoree",
        "maternity": "mother",
        "baby_shower": "mother",
        "valaikappu": "mother",
    }.get(event)


def _categories(event: str) -> list[str]:
    found = []
    for photo in _pool():
        if event not in photo["events"]:
            continue
        if photo["spec"].category not in found:
            found.append(photo["spec"].category)
    required = _must_include(event)
    if required and required in found:
        found.remove(required)
        found.insert(0, required)
    return found


def _scene_ok(photo: dict, event: str) -> bool:
    scene_key = photo["scenes"].get(event)
    if not scene_key:
        return False
    pack = EVENT_PACKS[event]
    scene = next((item for item in pack.scenes if item.key == scene_key), None)
    if scene is None:
        return False
    count = len(photo["faces"])
    if not (scene.min_faces <= count <= max(scene.max_faces, scene.min_faces)):
        return False
    photo_roles = set(photo["spec"].roles)
    scene_roles = set(scene.roles)
    if scene_roles and not (scene_roles & photo_roles) and photo_roles:
        return False
    needed = scene_roles & set(pack.principals)
    if needed and not needed <= photo_roles:
        return False
    return True


_SHAPE_MENU = {
    "bride": ("circle", "oval", "arch"),
    "groom": ("circle", "oval", "arch"),
    "solo": ("circle", "arch", "oval"),
    "mother": ("arch", "oval", "circle"),
    "honoree": ("arch", "circle", "oval"),
    "leader": ("circle", "arch"),
    "priest": ("arch", "circle"),
    "baby": ("circle", "oval"),
    "couple": ("arch", "rounded", "rect"),
    "ritual": ("arch", "rounded", "rect"),
    "family": ("rect",),
    "group": ("rect",),
    "detail": ("diamond", "hexagon", "rounded"),
    "building": ("rect",),
    "ritual_item": ("diamond", "rounded", "rect"),
}


def shapes_for(category: str, face_count: int, salt: int) -> list[str]:
    """Shapes that suit this slot, curved ones first, rectangle as the last resort."""
    menu = list(_SHAPE_MENU.get(category, ("rect",)))
    allowed = [shape for shape in menu if face_count <= SHAPE_MAX_FACES.get(shape, 30)]
    if "rect" not in allowed:
        allowed.append("rect")
    if not allowed:
        return ["rect"]
    turn = salt % len(allowed)
    return allowed[turn:] + allowed[:turn]


# The podium portraits are the same woman. The two valaikappu mother
# files are the same sitting portrait with different padding. One album
# may use each person once.
SAME_SUBJECT = {
    "fit-corporate-speaker-landscape.jpg": "podium-speaker",
    "fit-corporate-ceo-wide.jpg": "podium-speaker",
    "fit-valaikappu-mother-portrait.jpg": "valaikappu-mother",
    "fit-valaikappu-mother-wide.jpg": "valaikappu-mother",
    "fit-maternity-couple-portrait.jpg": "maternity-couple",
    "fit-maternity-couple-wide.jpg": "maternity-couple",
    "gen-maternity-mother-portrait.jpg": "generated-expectant-mother",
    "gen-babyshower-mother-portrait.jpg": "generated-expectant-mother",
    "gen-object-bangle-tray.jpg": "bangle-tray",
    "gen-hard-lowres-tray.jpg": "bangle-tray",
}


def _content_span(values, edge: int) -> tuple[int, int] | None:
    import numpy as np

    if len(values) < edge * 2 + 10:
        return None
    border = float(np.median(np.concatenate([values[:edge], values[-edge:]])))
    threshold = max(border * 5.0, 1.1)
    index = np.flatnonzero(values > threshold)
    if len(index) < 10:
        return None
    return int(index[0]), int(index[-1] + 1)


def _sharp_crop(image: Image.Image) -> Image.Image:
    """Drop the blurred padding that was added around a sample frame."""
    import numpy as np

    width, height = image.size
    arr = np.asarray(image).astype("float32")
    row = np.abs(arr[1:] - arr[:-1]).mean(axis=2).mean(axis=1)
    col = np.abs(arr[:, 1:] - arr[:, :-1]).mean(axis=2).mean(axis=0)
    vertical = _content_span(row, 24)
    horizontal = _content_span(col, 24)
    top, bottom = (0, height) if vertical is None else vertical
    left, right = (0, width) if horizontal is None else horizontal
    if (right - left) * (bottom - top) < 0.18 * width * height:
        return image
    if right - left < 360 or bottom - top < 360:
        return image
    if right - left > width * 0.98 and bottom - top > height * 0.98:
        return image
    return image.crop((left, top, right, bottom))


def _fit_shape(
    photo: dict,
    rect: tuple[int, int, int, int],
    salt: int,
    fold_ratio: float | None = None,
    cutouts: list[tuple[float, float, float, float]] | None = None,
    forced: str | None = None,
):
    _x, _y, width, height = rect
    one_person = len(primary_faces(photo["faces"])) == 1
    # An arch is kept for a single person. Other photographs may still use the
    # rectangle, or a spread with no single-person frame could not be filled.
    if forced in {"arch", "oval", "circle"} and not one_person:
        shapes = ["rect"]
    elif forced == "capsule" and len(photo["faces"]) > 1:
        shapes = ["rect"]
    elif forced and forced != "rect":
        shapes = [forced, "rect"]
    else:
        shapes = ["rect"]
    image_area = photo["image"].width * photo["image"].height
    for shape in shapes:
        crop = fit_in_mask(
            photo["image"].width,
            photo["image"].height,
            photo["faces"],
            width,
            height,
            shape,
            fold_ratio=fold_ratio,
            cutouts=cutouts,
        )
        # A building or still life must keep most of its frame. A thin slice
        # reads as a tiled sliver, not the photograph.
        if crop is not None and not photo["faces"] and image_area:
            if crop.w * crop.h < 0.50 * image_area:
                crop = None
        if crop is not None:
            return shape, crop
    return None


def _fits(photo: dict, rect: tuple[int, int, int, int], salt: int = 0) -> bool:
    return _fit_shape(photo, rect, salt) is not None


def _neighbors(rects: tuple[tuple[int, int, int, int], ...]) -> list[list[int]]:
    neigh = [[] for _ in rects]
    for i, left in enumerate(rects):
        for j in range(i + 1, len(rects)):
            if slots_touch(left, rects[j]):
                neigh[i].append(j)
                neigh[j].append(i)
    return neigh


def _conflict(seq: tuple[str, ...], neigh: list[list[int]]) -> bool:
    for index, others in enumerate(neigh):
        for other in others:
            if other > index and seq[index] == seq[other]:
                return True
    return False


def _iter_sequences(
    categories: list[str],
    count: int,
    neigh: list[list[int]],
    copies: dict[str, int],
    per_slot: list[list[str]] | None = None,
):
    """Distinct slot-type orders. Neighbours never share a type. Capped so a cell stays fast."""
    seen: set[tuple[str, ...]] = set()
    for rank in range(3600):
        seq: list[str] = []
        remaining = dict(copies)
        value = rank
        for slot in range(count):
            allowed = per_slot[slot] if per_slot else categories
            options = [
                category
                for category in allowed
                if remaining.get(category, 0) > 0
                and all(seq[other] != category for other in neigh[slot] if other < len(seq))
            ]
            if not options:
                seq = []
                break
            value, pick = divmod(value, len(options))
            category = options[pick]
            seq.append(category)
            remaining[category] -= 1
        if len(seq) != count:
            continue
        key = tuple(seq)
        if key in seen or _conflict(key, neigh):
            continue
        seen.add(key)
        yield key
        if len(seen) >= 400:
            break


def _seq_can_fit(seq, rects, photos, page_w: int) -> bool:
    for slot, category in enumerate(seq):
        fold = fold_ratio_of(rects[slot], page_w) if page_w else None
        holes = cutouts_for(rects, slot)
        if not any(
            photo["spec"].category == category
            and _fit_shape(photo, rects[slot], slot, fold, holes) is not None
            for photo in photos
        ):
            return False
    return True


def _place_backtrack(seq, rects, photos, page_w: int = 0, look: str = "", shapes: tuple[str, ...] | None = None) -> list[dict] | None:
    """Try every fitting photograph, not only the first one, when a page is tight."""
    chosen: list[dict | None] = [None] * len(rects)
    used: set[str] = set()
    subjects: set[str] = set()
    hashes: list[int] = []
    nodes = 0

    def walk(slot: int) -> bool:
        nonlocal nodes
        nodes += 1
        if nodes > 2500:
            return False
        if slot == len(rects):
            return _mix_ok(list(chosen), look) if look == "traditional_candid" else True
        for photo in photos:
            subject = photo.get("subject")
            if photo["spec"].category != seq[slot] or photo["id"] in used:
                continue
            if subject and subject in subjects:
                continue
            fitted = _fit_shape(
                photo,
                rects[slot],
                slot,
                fold_ratio_of(rects[slot], page_w) if page_w else None,
                cutouts_for(rects, slot),
                (shapes[slot] if shapes and slot < len(shapes) else None),
            )
            if fitted is None or any(visually_same(photo["hash"], prev) for prev in hashes):
                continue
            shape, _crop = fitted
            chosen[slot] = {**photo, "shape": shape, "rect": rects[slot]}
            used.add(photo["id"])
            if subject:
                subjects.add(subject)
            hashes.append(photo["hash"])
            if walk(slot + 1):
                return True
            hashes.pop()
            used.remove(photo["id"])
            if subject:
                subjects.discard(subject)
            chosen[slot] = None
        return False

    if not walk(0):
        return None
    return list(chosen)  # type: ignore[arg-type]


def _as_gallery(placed: list[dict], width: int, height: int) -> list[dict] | None:
    """Rebuild a short spread so every frame sits on one page and the gaps are even."""
    if not 2 <= len(placed) <= 4 or width < height:
        return None
    spec = _PAGE_SPEC.get((width, height))
    if spec is None:
        return None
    lo, hi = spec["lo"], spec["hi"]
    gutter = 48
    margin = 160
    mid = width // 2
    left_room = (mid - margin - gutter // 2) // 16 * 16
    right_x = (mid + gutter // 2) // 16 * 16
    right_room = (width - margin - right_x) // 16 * 16

    def fit_width(room: int, cell_h: int) -> int:
        widest = min(room, int(cell_h * hi) // 16 * 16)
        if widest < 400 or widest / cell_h < lo:
            return 0
        return widest

    def frame(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int] | None:
        w = w // 16 * 16
        h = h // 16 * 16
        if w < 400 or h < 400 or not (lo <= w / h <= hi):
            return None
        if x < 0 or y < 0 or x + w > width or y + h > height:
            return None
        if x < mid < x + w:
            return None
        return (x, y, w, h)

    count = len(placed)
    rects: list[tuple[int, int, int, int]] = []
    if count == 2:
        cell_h = int(min(left_room, right_room) / ((lo + hi) / 2)) // 16 * 16
        y = (height - cell_h) // 2 // 16 * 16
        for x, room in ((margin, left_room), (right_x, right_room)):
            made = frame(x, y, fit_width(room, cell_h), cell_h)
            if made is None:
                return None
            rects.append(made)
    elif count == 3:
        hero_h = int(left_room / ((lo + hi) / 2)) // 16 * 16
        hero_y = (height - hero_h) // 2 // 16 * 16
        hero = frame(margin, hero_y, fit_width(left_room, hero_h), hero_h)
        stack_h = (height - 2 * margin - gutter) // 2 // 16 * 16
        if hero is None:
            return None
        rects.append(hero)
        for index in range(2):
            y = margin + index * (stack_h + gutter)
            made = frame(right_x, y, fit_width(right_room, stack_h), stack_h)
            if made is None:
                return None
            rects.append(made)
    else:
        stack_h = (height - 2 * margin - gutter) // 2 // 16 * 16
        for x, room in ((margin, left_room), (right_x, right_room)):
            for index in range(2):
                y = margin + index * (stack_h + gutter)
                made = frame(x, y, fit_width(room, stack_h), stack_h)
                if made is None:
                    return None
                rects.append(made)
    rebuilt = []
    for index, photo in enumerate(placed):
        if _fit_shape(photo, rects[index], index) is None:
            return None
        rebuilt.append({**photo, "rect": rects[index], "shape": "rect"})
    return rebuilt


def _place_sequence(seq, rects, photos, neigh, salt: int = 0, page_w: int = 0, shapes: tuple[str, ...] | None = None) -> list[dict] | None:
    chosen: list[dict | None] = [None] * len(rects)
    used: set[str] = set()
    subjects: set[str] = set()
    hashes: list[int] = []
    ordered = photos[salt % len(photos):] + photos[: salt % len(photos)] if photos else photos
    for slot, category in enumerate(seq):
        placed = None
        fallback = None
        forced = shapes[slot] if shapes and slot < len(shapes) else None
        for photo in ordered:
            subject = photo.get("subject")
            if photo["spec"].category != category or photo["id"] in used:
                continue
            if subject and subject in subjects:
                continue
            fitted = _fit_shape(
                photo,
                rects[slot],
                salt + slot,
                fold_ratio_of(rects[slot], page_w) if page_w else None,
                cutouts_for(rects, slot),
                forced,
            )
            if fitted is None:
                continue
            if any(visually_same(photo["hash"], prev) for prev in hashes):
                continue
            if any(chosen[other] and chosen[other]["spec"].category == category for other in neigh[slot]):
                continue
            shape, _crop = fitted
            candidate = {**photo, "shape": shape, "rect": rects[slot]}
            keeps_shape = forced in (None, "rect", shape)
            if keeps_shape:
                placed = candidate
                if subject:
                    subjects.add(subject)
                break
            if fallback is None:
                fallback = candidate
        if placed is None:
            placed = fallback
            if placed is not None and placed.get("subject"):
                subjects.add(placed["subject"])
        if placed is None:
            return None
        chosen[slot] = placed
        used.add(placed["id"])
        hashes.append(placed["hash"])
    return list(chosen)  # type: ignore[arg-type]


def _search(event: str, rects, photos: list[dict], seed: int, banned: set[tuple[str, ...]]) -> list[dict] | None:
    categories = _categories(event)
    if not categories:
        return None
    target = _injection(seed, categories, len(rects))
    required = _must_include(event)
    if required and required in categories and required not in target:
        target[-1] = required
    order = list(range(len(rects)))
    # Prefer the salted sequence, then any other category that still fits.
    neigh = _neighbors(rects)

    can_require = False
    if required:
        can_require = any(
            photo["spec"].category == required and _fits(photo, rect)
            for photo in photos
            for rect in rects
        )

    def bt(slot: int, used_ids: set[str], used_hash: list[int], chosen: list[dict | None]) -> list[dict] | None:
        if slot == len(rects):
            seq = tuple(item["spec"].category for item in chosen)  # type: ignore[index]
            if seq in banned:
                return None
            if can_require and required not in seq:
                return None
            return list(chosen)  # type: ignore[arg-type]
        prefs = [target[slot]] + [cat for cat in categories if cat != target[slot]]
        for category in prefs:
            for photo in photos:
                if photo["spec"].category != category or photo["id"] in used_ids:
                    continue
                if not _scene_ok(photo, event) or not _fits(photo, rects[slot]):
                    continue
                if any(visually_same(photo["hash"], prev) for prev in used_hash):
                    continue
                if any(chosen[n] and chosen[n]["spec"].category == category for n in neigh[slot]):
                    continue
                chosen[slot] = photo
                used_ids.add(photo["id"])
                used_hash.append(photo["hash"])
                found = bt(slot + 1, used_ids, used_hash, chosen)
                if found is not None:
                    return found
                used_hash.pop()
                used_ids.remove(photo["id"])
                chosen[slot] = None
        return None

    return bt(0, set(), [], [None] * len(rects))


@lru_cache(maxsize=None)
def assign_cell(event: str, look: str, width: int, height: int) -> tuple[tuple[dict, ...], ...]:
    """One photograph list per template index. One chapter per spread."""
    from app.template_library.album_fill import fill_cell

    return fill_cell(event, look, width, height)




def _mix_ok(placed: list[dict], look: str) -> bool:
    """Traditional + Candid must show one formal frame and one candid frame when both exist."""
    if look != "traditional_candid":
        return True
    saw_formal = saw_candid = False
    tagged = False
    for item in placed:
        allowed = LOOK_OF.get(item["id"])
        if not allowed or allowed == ("traditional", "candid"):
            continue
        tagged = True
        if "traditional" in allowed and "candid" not in allowed:
            saw_formal = True
        if "candid" in allowed and "traditional" not in allowed:
            saw_candid = True
    if not tagged:
        return True
    return saw_formal and saw_candid


def kind_for(category: str, look: str) -> str:
    if category == "detail":
        return "detail"
    if category == "ritual":
        return "ritual"
    if category in {"couple", "family"}:
        return "hero"
    if category == "group":
        return "candid" if look == "candid" else "group"
    if look == "candid":
        return "candid"
    return "portrait"
