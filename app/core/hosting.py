"""Helpers for the secure test host: allowlist, client IP, device parsing,
automated-client detection, offline geo lookup and Tor exit flag.

Nothing here calls an outside service. Geo and Tor data are read from local
files when configured; when a file is missing the field stays empty ("unknown")
instead of being guessed.
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
from functools import lru_cache
from pathlib import Path

from .config import settings

logger = logging.getLogger(__name__)


# ----- allowlist ---------------------------------------------------------------
def _split(value: str) -> set[str]:
    return {e.strip().lower() for e in (value or "").split(",") if e.strip()}


def admin_emails() -> set[str]:
    return _split(settings.ADMIN_EMAILS)


def allowed_emails() -> set[str]:
    return _split(settings.ALLOWED_EMAILS) | admin_emails()


def allowlist_enforced() -> bool:
    return bool(settings.ACCESS_ALLOWLIST_ENFORCED)


def email_allowed(email: str | None) -> bool:
    if not allowlist_enforced():
        return True
    return bool(email) and email.strip().lower() in allowed_emails()


def tester_emails() -> set[str]:
    return _split(settings.ALLOWED_TESTER_EMAILS)


def tester_allowlist_active() -> bool:
    """True when ALLOWED_TESTER_EMAILS lists at least one email."""
    return bool(tester_emails())


def tester_email_allowed(email: str | None) -> bool:
    """Private tester gate for sign-up and sign-in. Open when the list is empty."""
    allowed = tester_emails()
    if not allowed:
        return True
    return bool(email) and email.strip().lower() in allowed


def is_admin_email(email: str | None) -> bool:
    """Emails in ADMIN_EMAILS get admin privileges (template upload, template admin)."""
    return bool(email) and email.strip().lower() in admin_emails()


def is_activity_admin(user) -> bool:
    """Who may open the Activity page and alerts."""
    email = (getattr(user, "email", "") or "").lower()
    if allowlist_enforced():
        return email in admin_emails()
    return getattr(user, "role", None) in ("ADMIN", "OWNER") or email in admin_emails()


# ----- request facts ---------------------------------------------------------------
def client_ip(request) -> str:
    headers = request.headers
    if settings.TRUST_PROXY_HEADERS:
        for name in ("cf-connecting-ip", "x-real-ip"):
            if headers.get(name):
                return headers[name].strip()
        xff = headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else ""


def fingerprint_hash(client_fp: str | None, user_agent: str | None) -> str:
    raw = f"{client_fp or ''}|{user_agent or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ----- user agent ----------------------------------------------------------------
def parse_user_agent(ua: str | None) -> dict:
    ua = ua or ""
    low = ua.lower()
    browser = "Unknown"
    for name, pat in (
        ("Edge", r"edg(?:e|a|ios)?/([\d.]+)"),
        ("Opera", r"(?:opr|opera)/([\d.]+)"),
        ("Samsung Internet", r"samsungbrowser/([\d.]+)"),
        ("Firefox", r"(?:firefox|fxios)/([\d.]+)"),
        ("Chrome", r"(?:chrome|crios)/([\d.]+)"),
        ("Safari", r"version/([\d.]+).*safari"),
    ):
        m = re.search(pat, low)
        if m:
            browser = f"{name} {m.group(1).split('.')[0]}"
            break
    if "headlesschrome" in low:
        browser = "Headless Chrome"
    os_name = "Unknown"
    if "windows nt 10" in low:
        os_name = "Windows 10/11"
    elif "windows" in low:
        os_name = "Windows"
    elif "android" in low:
        m = re.search(r"android ([\d.]+)", low)
        os_name = f"Android {m.group(1)}" if m else "Android"
    elif "iphone" in low or "ipad" in low or "ipod" in low:
        m = re.search(r"os (\d+)[_\d]*", low)
        os_name = f"iOS {m.group(1)}" if m else "iOS"
    elif "mac os x" in low or "macintosh" in low:
        os_name = "macOS"
    elif "cros" in low:
        os_name = "ChromeOS"
    elif "linux" in low:
        os_name = "Linux"
    if "ipad" in low or "tablet" in low or ("android" in low and "mobile" not in low):
        device = "Tablet"
    elif "mobi" in low or "iphone" in low:
        device = "Mobile"
    elif not ua:
        device = "Unknown"
    else:
        device = "Desktop"
    return {"browser": browser, "os": os_name, "device_type": device}


# Known crawlers / AI fetchers / scripted clients (matched case-insensitively).
AUTOMATED_AGENTS = (
    "gptbot", "chatgpt-user", "oai-searchbot", "claudebot", "claude-user", "claude-web",
    "anthropic-ai", "perplexitybot", "perplexity-user", "google-extended", "googleother",
    "bytespider", "ccbot", "amazonbot", "applebot-extended", "meta-externalagent",
    "meta-externalfetcher", "facebookbot", "cohere-ai", "cohere-training", "youbot",
    "diffbot", "imagesiftbot", "omgili", "timpibot", "ai2bot", "petalbot", "scrapy",
    "headlesschrome", "phantomjs", "puppeteer", "playwright", "selenium", "curl/", "wget/",
    "python-requests", "python-urllib", "aiohttp", "httpx", "go-http-client", "okhttp",
    "java/", "libwww-perl", "node-fetch", "axios/", "postmanruntime", "insomnia",
)


def automated_agent(ua: str | None) -> str | None:
    """Return the matched marker when the user agent looks like a crawler or script."""
    low = (ua or "").lower().strip()
    if not low:
        return "empty-user-agent"
    for marker in AUTOMATED_AGENTS:
        if marker in low:
            return marker.rstrip("/")
    if re.search(r"\b(bot|crawler|spider|scraper)\b", low):
        return "generic-bot"
    return None


# ----- geo / network --------------------------------------------------------------
@lru_cache(maxsize=1)
def _geo_reader():
    path = settings.GEOIP_CITY_DB
    if not path or not Path(path).is_file():
        return None
    try:
        import maxminddb  # type: ignore

        return maxminddb.open_database(path)
    except Exception as exc:  # pragma: no cover - optional dependency
        logger.warning("Geo database not loaded: %s", exc)
        return None


@lru_cache(maxsize=1)
def _tor_exits() -> frozenset[str] | None:
    path = settings.TOR_EXIT_LIST
    if not path or not Path(path).is_file():
        return None
    return frozenset(line.strip() for line in Path(path).read_text().splitlines() if line.strip() and not line.startswith("#"))


def geo_lookup(ip: str, request=None) -> dict:
    out = {"country": None, "city": None}
    try:
        addr = ipaddress.ip_address(ip)
        if addr.is_private or addr.is_loopback:
            return {"country": "local", "city": None}
    except ValueError:
        return out
    reader = _geo_reader()
    if reader is not None:
        try:
            rec = reader.get(ip) or {}
            out["country"] = (rec.get("country") or {}).get("iso_code")
            names = (rec.get("city") or {}).get("names") or {}
            out["city"] = names.get("en")
        except Exception:
            pass
    if not out["country"] and request is not None and settings.TRUST_PROXY_HEADERS:
        cc = request.headers.get("cf-ipcountry")
        if cc and cc not in ("XX", "T1"):
            out["country"] = cc
    return out


def network_flag(ip: str, request=None) -> str:
    """'tor' when the IP is on the local Tor exit list; otherwise 'unknown'.

    VPN detection needs a commercial IP-intelligence feed, so VPNs are never
    claimed: anything not on the Tor list is reported as 'unknown'.
    """
    if request is not None and settings.TRUST_PROXY_HEADERS and request.headers.get("cf-ipcountry") == "T1":
        return "tor"
    exits = _tor_exits()
    if exits is not None and ip in exits:
        return "tor"
    return "unknown"


def device_facts(request, client: dict | None = None) -> dict:
    ip = client_ip(request)
    ua = request.headers.get("user-agent", "")
    facts = {"ip": ip, "user_agent": ua[:1000], **parse_user_agent(ua), **geo_lookup(ip, request)}
    facts["network_flag"] = network_flag(ip, request)
    client = client or {}
    for key in ("screen", "timezone", "language"):
        val = client.get(key) or request.headers.get(f"x-client-{key}")
        facts[key] = str(val)[:120] if val else None
    return facts
