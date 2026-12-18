"""Dynamic event profiles, visual themes, film modes, and aspect ratios for Album Intelligence Video Studio."""
from __future__ import annotations

from pathlib import Path
from typing import Any

# Preferred editorial serif and clean sans fonts present on Linux / macOS / Windows
_SERIF_CANDIDATES = [
    "/usr/share/fonts/truetype/sand-box/google/Cormorant SC/CormorantSC-Regular.ttf",
    "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-SemiBoldItalic.ttf",
    "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-Bold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Noto Serif/NotoSerif-VariableFont_wdth,wght.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]

_SERIF_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-Bold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Cormorant Unicase/CormorantUnicase-SemiBold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Noto Serif/NotoSerif-VariableFont_wdth,wght.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]

_SANS_CANDIDATES = [
    "/usr/share/fonts/truetype/sand-box/google/Noto Sans/NotoSans-VariableFont_wdth,wght.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

_SANS_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Noto Sans/NotoSans-VariableFont_wdth,wght.ttf",
]


def resolve_font(kind: str = "serif") -> str | None:
    pool = {
        "serif": _SERIF_CANDIDATES,
        "serif_bold": _SERIF_BOLD_CANDIDATES,
        "sans": _SANS_CANDIDATES,
        "sans_bold": _SANS_BOLD_CANDIDATES,
    }.get(kind, _SANS_CANDIDATES)
    for path in pool:
        if Path(path).exists():
            return path
    return None


EVENT_PROFILES: dict[str, dict[str, Any]] = {
    "wedding": {
        "id": "wedding",
        "label": "Wedding",
        "subtitle": "Timeless ceremony & celebration film",
        "kicker": "A WEDDING FILM",
        "outro_line": "Forever Begins Today",
        "default_theme": "royal_classic",
        "default_music": "royal-strings",
        "chapters": [
            {"id": "venue", "number": "01", "label": "THE VENUE", "role_hint": "establishing"},
            {"id": "portraits", "number": "02", "label": "THE COUPLE", "role_hint": "portrait"},
            {"id": "ceremony", "number": "03", "label": "THE CEREMONY", "role_hint": "ceremony"},
            {"id": "celebration", "number": "04", "label": "CELEBRATION", "role_hint": "celebration"},
        ],
    },
    "reception": {
        "id": "reception",
        "label": "Reception",
        "subtitle": "Evening glamour, toasts & dance",
        "kicker": "RECEPTION FILM",
        "outro_line": "An Evening to Remember",
        "default_theme": "warm_cinematic",
        "default_music": "celebration-groove",
        "chapters": [
            {"id": "arrival", "number": "01", "label": "THE ARRIVAL", "role_hint": "establishing"},
            {"id": "couple", "number": "02", "label": "GRAND ENTRY", "role_hint": "portrait"},
            {"id": "toasts", "number": "03", "label": "TOASTS & SMILES", "role_hint": "ceremony"},
            {"id": "party", "number": "04", "label": "THE CELEBRATION", "role_hint": "celebration"},
        ],
    },
    "engagement": {
        "id": "engagement",
        "label": "Engagement",
        "subtitle": "Intimate promise & ring ceremony",
        "kicker": "ENGAGEMENT FILM",
        "outro_line": "Two Hearts, One Promise",
        "default_theme": "modern_editorial",
        "default_music": "royal-strings",
        "chapters": [
            {"id": "setting", "number": "01", "label": "THE SETTING", "role_hint": "establishing"},
            {"id": "portraits", "number": "02", "label": "TOGETHER", "role_hint": "portrait"},
            {"id": "rings", "number": "03", "label": "THE PROMISE", "role_hint": "ceremony"},
            {"id": "family", "number": "04", "label": "BLESSINGS", "role_hint": "celebration"},
        ],
    },
    "birthday": {
        "id": "birthday",
        "label": "Birthday",
        "subtitle": "Joyful milestones, cake & laughter",
        "kicker": "BIRTHDAY FILM",
        "outro_line": "Cheers to Another Wonderful Year",
        "default_theme": "vibrant_celebration",
        "default_music": "celebration-groove",
        "chapters": [
            {"id": "decor", "number": "01", "label": "THE PARTY", "role_hint": "establishing"},
            {"id": "star", "number": "02", "label": "THE CELEBRANT", "role_hint": "portrait"},
            {"id": "cake", "number": "03", "label": "CAKE & WISHES", "role_hint": "ceremony"},
            {"id": "fun", "number": "04", "label": "PURE JOY", "role_hint": "celebration"},
        ],
    },
    "baby_shower": {
        "id": "baby_shower",
        "label": "Baby Shower",
        "subtitle": "Warm blessings & tender moments",
        "kicker": "A CELEBRATION OF NEW LIFE",
        "outro_line": "Welcoming Little Miracles",
        "default_theme": "warm_cinematic",
        "default_music": "warm-cinema",
        "chapters": [
            {"id": "welcome", "number": "01", "label": "THE GATHERING", "role_hint": "establishing"},
            {"id": "glow", "number": "02", "label": "RADIANT MOMENTS", "role_hint": "portrait"},
            {"id": "blessings", "number": "03", "label": "BLESSINGS", "role_hint": "ceremony"},
            {"id": "family", "number": "04", "label": "WITH LOVED ONES", "role_hint": "celebration"},
        ],
    },
    "family": {
        "id": "family",
        "label": "Family Event",
        "subtitle": "Generations together in timeless warmth",
        "kicker": "FAMILY MEMORIES",
        "outro_line": "Moments Held Close Forever",
        "default_theme": "warm_cinematic",
        "default_music": "warm-cinema",
        "chapters": [
            {"id": "home", "number": "01", "label": "THE GATHERING", "role_hint": "establishing"},
            {"id": "portraits", "number": "02", "label": "PORTRAITS", "role_hint": "portrait"},
            {"id": "moments", "number": "03", "label": "SHARED STORIES", "role_hint": "ceremony"},
            {"id": "together", "number": "04", "label": "TOGETHER", "role_hint": "celebration"},
        ],
    },
    "corporate": {
        "id": "corporate",
        "label": "Corporate",
        "subtitle": "Crisp editorial recap & keynote highlights",
        "kicker": "EVENT RECAP FILM",
        "outro_line": "Thank You for Being Part of It",
        "default_theme": "modern_editorial",
        "default_music": "editorial-minimal",
        "chapters": [
            {"id": "arrival", "number": "01", "label": "ARRIVAL & STAGE", "role_hint": "establishing"},
            {"id": "keynote", "number": "02", "label": "KEYNOTE", "role_hint": "portrait"},
            {"id": "sessions", "number": "03", "label": "IN ACTION", "role_hint": "ceremony"},
            {"id": "networking", "number": "04", "label": "CONNECTIONS", "role_hint": "celebration"},
        ],
    },
    "custom": {
        "id": "custom",
        "label": "Custom Event",
        "subtitle": "Tailored cinematic edit for any occasion",
        "kicker": "A CINEMATIC FILM",
        "outro_line": "Crafted to Remember",
        "default_theme": "royal_classic",
        "default_music": "warm-cinema",
        "chapters": [
            {"id": "opening", "number": "01", "label": "OPENING", "role_hint": "establishing"},
            {"id": "highlights", "number": "02", "label": "HIGHLIGHTS", "role_hint": "portrait"},
            {"id": "moments", "number": "03", "label": "KEY MOMENTS", "role_hint": "ceremony"},
            {"id": "finale", "number": "04", "label": "FINALE", "role_hint": "celebration"},
        ],
    },
}


VISUAL_THEMES: dict[str, dict[str, Any]] = {
    "royal_classic": {
        "id": "royal_classic",
        "label": "Royal Classic",
        "tagline": "Champagne gold, editorial serif & stately warm film grade",
        "swatch": ["#14100c", "#d4af37", "#f6efe4"],
        "bg_rgb": (18, 14, 11),
        "bg_glow_rgb": (54, 41, 24),
        "accent_rgb": (212, 175, 95),
        "text_rgb": (248, 243, 234),
        "muted_rgb": (196, 184, 165),
        "grade_vf": "eq=contrast=1.06:brightness=0.01:saturation=1.08,colorbalance=rs=0.04:gs=0.01:bs=-0.04:rm=0.03:bm=-0.02,vignette=PI/6",
        "transition": "fade",
        "transition_duration": 0.45,
        "light_leak": True,
        "title_font": "serif_bold",
    },
    "modern_editorial": {
        "id": "modern_editorial",
        "label": "Modern Editorial",
        "tagline": "Crisp obsidian & ivory, neutral cinema contrast & clean cuts",
        "swatch": ["#121316", "#c4a35a", "#f5f4f0"],
        "bg_rgb": (16, 17, 20),
        "bg_glow_rgb": (36, 38, 44),
        "accent_rgb": (200, 174, 118),
        "text_rgb": (247, 246, 243),
        "muted_rgb": (176, 176, 182),
        "grade_vf": "eq=contrast=1.08:brightness=0.0:saturation=0.98,colorbalance=rs=0.01:gs=0.0:bs=0.01,vignette=PI/7",
        "transition": "smoothleft",
        "transition_duration": 0.4,
        "light_leak": False,
        "title_font": "sans_bold",
    },
    "warm_cinematic": {
        "id": "warm_cinematic",
        "label": "Warm Cinematic",
        "tagline": "Golden-hour amber glow, gentle slow-mo & light-leak dissolves",
        "swatch": ["#1a110a", "#e0a96d", "#f7ece0"],
        "bg_rgb": (24, 16, 10),
        "bg_glow_rgb": (74, 47, 24),
        "accent_rgb": (228, 172, 108),
        "text_rgb": (250, 241, 230),
        "muted_rgb": (204, 183, 160),
        "grade_vf": "eq=contrast=1.05:brightness=0.015:saturation=1.12,colorbalance=rs=0.06:gs=0.02:bs=-0.05:rh=0.04:bh=-0.03,vignette=PI/5.5",
        "transition": "fade",
        "transition_duration": 0.5,
        "light_leak": True,
        "title_font": "serif",
    },
    "vibrant_celebration": {
        "id": "vibrant_celebration",
        "label": "Vibrant Celebration",
        "tagline": "Rich true-colour pop, energetic beat cuts & lively pacing",
        "swatch": ["#14121d", "#e89f48", "#ffffff"],
        "bg_rgb": (19, 17, 28),
        "bg_glow_rgb": (56, 38, 64),
        "accent_rgb": (236, 164, 78),
        "text_rgb": (252, 250, 247),
        "muted_rgb": (196, 190, 206),
        "grade_vf": "eq=contrast=1.07:brightness=0.01:saturation=1.18,colorbalance=rs=0.02:gs=0.01:bs=-0.01,vignette=PI/8",
        "transition": "fade",
        "transition_duration": 0.35,
        "light_leak": False,
        "title_font": "sans_bold",
    },
}


FILM_MODES: dict[str, dict[str, Any]] = {
    "teaser": {
        "id": "teaser",
        "label": "Teaser Reel",
        "duration_label": "45–60 sec",
        "description": "Fast beat-synced hero moments for instant sharing",
        "target_seconds": 50,
        "min_clip_s": 2.2,
        "max_clip_s": 3.8,
        "max_shots": 14,
        "slow_mo_slots": 2,
        "orig_audio_gain": 0.14,
        "bgm_gain": 0.88,
        "chapter_cards": False,
        "chronological": False,
    },
    "highlight": {
        "id": "highlight",
        "label": "Cinematic Highlight",
        "duration_label": "2–5 min",
        "description": "Story-arc wedding or event film with slow-mo, titles & BGM",
        "target_seconds": 180,
        "min_clip_s": 2.8,
        "max_clip_s": 5.2,
        "max_shots": 36,
        "slow_mo_slots": 3,
        "orig_audio_gain": 0.22,
        "bgm_gain": 0.82,
        "chapter_cards": False,
        "chronological": False,
    },
    "full_film": {
        "id": "full_film",
        "label": "Full Event Film",
        "duration_label": "30–60+ min",
        "description": "Chronological rituals & speeches with preserved live audio and soft ducked BGM",
        "target_seconds": 3600,
        "min_clip_s": 5.0,
        "max_clip_s": 18.0,
        "max_shots": 240,
        "slow_mo_slots": 4,
        "orig_audio_gain": 0.88,
        "bgm_gain": 0.28,
        "chapter_cards": True,
        "chronological": True,
    },
}


ASPECT_RATIOS: dict[str, dict[str, Any]] = {
    "16:9": {
        "id": "16:9",
        "label": "16:9 Cinematic",
        "subtitle": "TV, YouTube & Cinema",
        "width": 1280,
        "height": 720,
        "hd_width": 1920,
        "hd_height": 1080,
    },
    "9:16": {
        "id": "9:16",
        "label": "9:16 Vertical Reel",
        "subtitle": "Instagram, Shorts & WhatsApp",
        "width": 720,
        "height": 1280,
        "hd_width": 1080,
        "hd_height": 1920,
    },
    "1:1": {
        "id": "1:1",
        "label": "1:1 Square",
        "subtitle": "Editorial Feed & Keepsake",
        "width": 720,
        "height": 720,
        "hd_width": 1080,
        "hd_height": 1080,
    },
}


def get_event_profile(event_type: str | None) -> dict[str, Any]:
    key = (event_type or "wedding").strip().lower().replace("-", "_").replace(" ", "_")
    return EVENT_PROFILES.get(key, EVENT_PROFILES["custom"])


def get_theme(theme_id: str | None) -> dict[str, Any]:
    key = (theme_id or "royal_classic").strip().lower().replace("-", "_")
    return VISUAL_THEMES.get(key, VISUAL_THEMES["royal_classic"])


def get_film_mode(mode_id: str | None) -> dict[str, Any]:
    key = (mode_id or "highlight").strip().lower().replace("-", "_")
    return FILM_MODES.get(key, FILM_MODES["highlight"])


def get_aspect_ratio(ratio_id: str | None) -> dict[str, Any]:
    key = (ratio_id or "16:9").strip()
    return ASPECT_RATIOS.get(key, ASPECT_RATIOS["16:9"])
