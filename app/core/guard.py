"""HTTP guard for the secure test host.

Runs on every request: blocks automated clients, rate-limits, enforces a valid
allowlisted session on the API, logs key actions and adds security headers.
Everything is controlled by settings and is a no-op for local development
except the security headers.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse

from .config import settings
from .hosting import allowlist_enforced, automated_agent, client_ip, device_facts

API = settings.API_V1_STR
PUBLIC_API = {f"{API}/auth/login", f"{API}/auth/logout", f"{API}/activity/edge"}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "X-Robots-Tag": "noindex, nofollow, noarchive, nosnippet, noimageindex",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), display-capture=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'",
}

# (method, path regex, event name) for actions that go to the activity log.
ACTIONS = [
    ("POST", r"/images/\d+/presigned-upload$", "upload-start"),
    ("POST", r"/images/\d+/(images|upload)$", "upload"),
    ("POST", r"/albums/\d+/uploads/multipart$", "upload-start"),
    ("POST", r"/albums/\d+/uploads/multipart/[^/]+/complete$", "upload"),
    ("POST", r"/albums/\d+/uploads(/[^/]+/complete)?$", "upload"),
    ("POST", r"/albums/\d+/footage$", "footage-upload"),
    ("POST", r"/albums/\d+/songs$", "song-upload"),
    ("DELETE", r"/albums/\d+/(footage|songs)/\d+$", "media-delete"),
    ("POST", r"/albums/?$", "album-create"),
    ("PATCH", r"/albums/\d+$", "album-update"),
    ("POST", r"/albums/\d+/select-template$", "template-select"),
    ("POST", r"/albums/\d+/auto-fill$", "auto-fill"),
    ("POST", r"/albums/\d+/match$", "auto-match"),
    ("POST", r"/albums/\d+/batch$", "batch-run"),
    ("POST", r"/albums/\d+/identities.*", "face-identity"),
    ("POST", r"/albums/\d+/faces/detect.*", "face-detect"),
    ("POST", r"/albums/\d+/background-config$", "background-config"),
    ("PATCH", r"/slot-assignments/slots/\d+$", "slot-edit"),
    ("POST", r"/slot-rules/?$", "slot-brief-edit"),
    ("PATCH", r"/slot-rules/\d+$", "slot-brief-edit"),
    ("DELETE", r"/slot-rules/\d+$", "slot-brief-edit"),
    ("POST", r"/albums/\d+/sync-slot-rules$", "slot-brief-edit"),
    ("PUT", r"/albums/\d+/edits$", "photo-edit"),
    ("PATCH", r"/images/\d+/images/\d+$", "photo-edit"),
    ("PUT", r"/albums/\d+/film$", "video-edit"),
    ("POST", r"/albums/\d+/film/auto$", "video-auto"),
    ("POST", r"/albums/\d+/film/render$", "video-render"),
    ("POST", r"/albums/\d+/render$", "album-render"),
    ("POST", r"/render/?$", "album-render"),
    ("POST", r"/albums/\d+/export$", "export"),
    ("GET", r"/film-files/\d+/.+", "download-video"),
    ("GET", r"/admin/template-sets/\d+/slot-rules\.(csv|json)$", "download-slot-rules"),
    ("GET", r"/admin/activity/export\.csv$", "download-activity-csv"),
    ("POST", r"/admin/template-sets/?$", "admin-upload"),
    ("POST", r"/admin/template-sets/\d+/templates/\d+$", "admin-template-edit"),
    ("POST", r"/admin/template-sets/\d+/(publish|unpublish|archive)$", "admin-publish"),
    ("PUT", r"/admin/template-sets/\d+/slot-rules$", "admin-slot-rules"),
    ("POST", r"/admin/template-sets/\d+/slot-rules/import$", "admin-upload"),
    ("DELETE", r"/admin/template-sets/\d+$", "admin-delete"),
    ("POST", r"/templates/(import-image)?$", "admin-upload"),
    ("POST", r"/registration/\d+/register$", "face-registration"),
]
_ACTIONS = [(m, re.compile("^" + re.escape(API) + p), name) for m, p, name in ACTIONS]


def action_for(method: str, path: str) -> str | None:
    for m, rx, name in _ACTIONS:
        if m == method and rx.match(path):
            return name
    return None


class _Limiter:
    def __init__(self) -> None:
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: float = 60.0) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(self.hits) > 50000:
            self.hits.clear()
        return True


limiter = _Limiter()


def _headers(response, request: Request):
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.headers.get("x-forwarded-proto", request.url.scheme) == "https" or "https" in (request.headers.get("cf-visitor") or ""):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if "server" in response.headers:
        del response.headers["server"]
    loc = response.headers.get("location")
    if loc:
        # Never reveal the internal address in redirects (e.g. trailing-slash redirects).
        response.headers["location"] = re.sub(r"^https?://(127\.0\.0\.1|localhost|0\.0\.0\.0)(:\d+)?", "", loc)
    return response


def _deny(status: int, detail: str, request: Request):
    return _headers(JSONResponse(status_code=status, content={"detail": detail}), request)


async def guard(request: Request, call_next):
    from ..services import audit
    from ..services.sessions import resolve

    path = request.url.path
    method = request.method
    if path == "/health":
        return _headers(await call_next(request), request)

    if settings.BLOCK_AUTOMATED_CLIENTS and path != f"{API}/activity/edge":
        matched = automated_agent(request.headers.get("user-agent"))
        if matched:
            facts = device_facts(request)
            await audit.record_event("bot", "automated-client-blocked", path=path[:500], method=method,
                                     status_code=403, detail={"matched": matched, "at": "api"}, **facts)
            asyncio.create_task(audit.raise_alert(
                "bot-attempt", f"Blocked an automated client / AI fetcher ({matched}) from {facts['ip']} on {path}.",
                ip=facts["ip"], detail={"user_agent": facts["user_agent"], "path": path, "matched": matched}, dedupe_minutes=30))
            return _deny(403, "Access restricted", request)

    ip = client_ip(request)
    if path == f"{API}/auth/login" and method == "POST":
        if not limiter.allow(f"login:{ip}", settings.RATE_LIMIT_LOGIN_PER_MIN):
            return _deny(429, "Too many attempts. Please wait a minute and try again.", request)
    elif not limiter.allow(f"api:{ip}", settings.RATE_LIMIT_API_PER_MIN):
        return _deny(429, "Too many requests. Please slow down.", request)

    user = sess = None
    if allowlist_enforced():
        if not path.startswith(API + "/"):
            return _deny(404, "Not Found", request)
        if path not in PUBLIC_API and method != "OPTIONS":
            user, sess, reason = await resolve(request)
            if user is None:
                if reason == "not-allowed":
                    return _deny(403, "Access restricted", request)
                detail = "Session ended: " + reason.split(":", 1)[1] if reason.startswith("ended:") else "Sign-in required"
                return _deny(401, detail, request)

    started = time.monotonic()
    response = await call_next(request)
    name = action_for(method, path)
    if name:
        if user is None:
            try:
                user, sess, _ = await resolve(request)
            except Exception:
                user = sess = None
        # Logged in the background so the request never waits on a second DB connection.
        asyncio.create_task(audit.record_event(
            "action", name, user_id=getattr(user, "id", None), email=getattr(user, "email", None),
            session_id=getattr(sess, "id", None), path=path[:500], method=method,
            status_code=response.status_code, duration_ms=int((time.monotonic() - started) * 1000),
            **device_facts(request),
        ))
    return _headers(response, request)
