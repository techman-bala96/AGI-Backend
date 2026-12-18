"""Activity log API for the secure test host.

- POST /activity/events        signed-in browser: page views, time on page, client events
- POST /activity/edge          frontend edge only (shared secret): visits and blocked bots
- GET  /admin/activity/...     owner/admin only: events, sessions, alerts, CSV export
"""
from __future__ import annotations

import asyncio
import csv
import hmac
import io
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, distinct, func, select

from ...api.deps import CurrentUser, RequireActivityAdmin
from ...core.config import settings
from ...core.hosting import geo_lookup, network_flag, parse_user_agent
from ...core.security import decode_access_token
from ...db.session import get_db
from ...models.models import AuditEvent, AuthSession, SecurityAlert
from ...services import audit
from ...services.sessions import resolve

router = APIRouter()
IST = ZoneInfo("Asia/Kolkata")

# Client-side event names the browser may send. Anything else is stored as "other".
CLIENT_EVENTS = {
    "page-view", "page-leave", "copy", "cut", "print", "download", "printscreen-key",
    "devtools-open", "tab-hidden", "tab-visible", "right-click", "drag-blocked",
    "save-shortcut", "select-all", "screen-share-attempt",
}


class ClientEvent(BaseModel):
    event: str = Field(max_length=60)
    path: str | None = Field(default=None, max_length=500)
    duration_ms: int | None = None
    referrer: str | None = Field(default=None, max_length=500)
    detail: dict | None = None


class ClientBatch(BaseModel):
    events: list[ClientEvent] = Field(max_length=50)
    screen: str | None = None
    timezone: str | None = None
    language: str | None = None


@router.post("/activity/events")
async def client_events(batch: ClientBatch, request: Request, user: CurrentUser):
    from ...core.hosting import device_facts

    _u, sess, _r = await resolve(request)
    facts = device_facts(request, batch.model_dump())
    for ev in batch.events:
        name = ev.event if ev.event in CLIENT_EVENTS else "other"
        category = "page" if name in ("page-view", "page-leave") else "client"
        detail = dict(ev.detail or {})
        if name == "other":
            detail["sent_as"] = ev.event[:60]
        await audit.record_event(
            category, name, user_id=user.id, email=user.email, session_id=sess.id if sess else None,
            path=ev.path, duration_ms=ev.duration_ms, referrer=ev.referrer, detail=detail or None, **facts,
        )
        if name == "devtools-open":
            asyncio.create_task(audit.raise_alert("devtools-open", f"{user.email} may have opened browser developer tools on {ev.path} (best-effort signal).",
                                                  email=user.email, ip=facts["ip"], severity="info", detail={"path": ev.path}))
    return {"ok": True, "stored": len(batch.events)}


class EdgeRecord(BaseModel):
    kind: str  # visit | bot
    path: str | None = None
    method: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    referrer: str | None = None
    country: str | None = None
    matched: str | None = None
    token: str | None = None


@router.post("/activity/edge")
async def edge_record(rec: EdgeRecord, request: Request):
    secret = settings.EDGE_SHARED_SECRET
    if not secret or not hmac.compare_digest(request.headers.get("x-edge-secret", ""), secret):
        raise HTTPException(status_code=404, detail="Not Found")
    ip = (rec.ip or "").split(",")[0].strip()
    ua = (rec.user_agent or "")[:1000]
    geo = geo_lookup(ip)
    if not geo.get("country") and rec.country and rec.country not in ("XX", "T1"):
        geo["country"] = rec.country
    facts = {"ip": ip, "user_agent": ua, **parse_user_agent(ua), **geo,
             "network_flag": "tor" if rec.country == "T1" else network_flag(ip)}
    user_id = email = sid = None
    if rec.token:
        payload = decode_access_token(rec.token) or {}
        sid = payload.get("sid")
        try:
            user_id = int(payload.get("sub")) if payload.get("sub") else None
        except (TypeError, ValueError):
            user_id = None
        if sid:
            async for db in get_db():
                row = (await db.execute(select(AuthSession.email).where(AuthSession.id == sid))).first()
                email = row[0] if row else None
    if rec.kind == "bot":
        await audit.record_event("bot", "automated-client-blocked", path=(rec.path or "")[:500], method=rec.method,
                                 status_code=403, referrer=rec.referrer, detail={"matched": rec.matched}, **facts)
        asyncio.create_task(audit.raise_alert(
            "bot-attempt", f"Blocked an automated client / AI fetcher ({rec.matched}) from {ip or '?'} on {rec.path}.",
            ip=ip, detail={"user_agent": ua, "path": rec.path, "matched": rec.matched}, dedupe_minutes=30))
    else:
        await audit.record_event("visit", "anonymous-visit" if not user_id else "signed-in-visit",
                                 user_id=user_id, email=email, session_id=sid, path=(rec.path or "")[:500],
                                 method=rec.method, referrer=rec.referrer, **facts)
    return {"ok": True}


# ----- admin views --------------------------------------------------------------
def _ist_range(date_from: str | None, date_to: str | None):
    conds = []
    if date_from:
        start = datetime.fromisoformat(date_from).replace(tzinfo=IST)
        conds.append(start)
    else:
        conds.append(None)
    if date_to:
        end = datetime.fromisoformat(date_to).replace(tzinfo=IST) + timedelta(days=1)
        conds.append(end)
    else:
        conds.append(None)
    return conds


def _event_filters(email, category, event, session_id, date_from, date_to, anonymous):
    f = []
    if email:
        f.append(AuditEvent.email == email.lower())
    if category:
        f.append(AuditEvent.category.in_(category.split(",")))
    if event:
        f.append(AuditEvent.event == event)
    if session_id:
        f.append(AuditEvent.session_id == session_id)
    if anonymous:
        f.append(AuditEvent.user_id.is_(None))
    start, end = _ist_range(date_from, date_to)
    if start:
        f.append(AuditEvent.created_at >= start)
    if end:
        f.append(AuditEvent.created_at < end)
    return f


def _ist(dt):
    return dt.astimezone(IST).isoformat() if dt else None


def _row(e: AuditEvent) -> dict:
    return {
        "id": e.id, "time_ist": _ist(e.created_at), "category": e.category, "event": e.event,
        "email": e.email, "session_id": e.session_id, "path": e.path, "method": e.method,
        "status_code": e.status_code, "duration_ms": e.duration_ms, "ip": e.ip, "browser": e.browser,
        "os": e.os, "device_type": e.device_type, "screen": e.screen, "timezone": e.timezone,
        "language": e.language, "referrer": e.referrer, "country": e.country, "city": e.city,
        "network_flag": e.network_flag, "user_agent": e.user_agent, "detail": e.detail,
    }


@router.get("/admin/activity/events")
async def list_events(_: RequireActivityAdmin, db=Depends(get_db), email: str | None = None,
                      category: str | None = None, event: str | None = None, session_id: str | None = None,
                      date_from: str | None = None, date_to: str | None = None, anonymous: bool = False,
                      limit: int = Query(200, le=1000), offset: int = 0):
    f = _event_filters(email, category, event, session_id, date_from, date_to, anonymous)
    q = select(AuditEvent).where(and_(*f)) if f else select(AuditEvent)
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return {"total": total, "items": [_row(e) for e in rows]}


@router.get("/admin/activity/sessions")
async def list_sessions(_: RequireActivityAdmin, db=Depends(get_db), email: str | None = None,
                        date_from: str | None = None, date_to: str | None = None, limit: int = Query(200, le=1000)):
    f = []
    if email:
        f.append(AuthSession.email == email.lower())
    start, end = _ist_range(date_from, date_to)
    if start:
        f.append(AuthSession.created_at >= start)
    if end:
        f.append(AuthSession.created_at < end)
    q = select(AuthSession).where(and_(*f)) if f else select(AuthSession)
    rows = (await db.execute(q.order_by(AuthSession.created_at.desc()).limit(limit))).scalars().all()
    counts = {}
    if rows:
        ids = [s.id for s in rows]
        for sid, n in (await db.execute(select(AuditEvent.session_id, func.count()).where(AuditEvent.session_id.in_(ids)).group_by(AuditEvent.session_id))).all():
            counts[sid] = n
    t = datetime.now(timezone.utc)
    idle = timedelta(minutes=settings.SESSION_IDLE_MINUTES)
    out = []
    for s in rows:
        active = s.revoked_at is None and (not s.expires_at or s.expires_at > t) and (not s.last_seen_at or t - s.last_seen_at <= idle)
        out.append({
            "id": s.id, "email": s.email, "started_ist": _ist(s.created_at), "last_seen_ist": _ist(s.last_seen_at),
            "ended_ist": _ist(s.revoked_at), "ended_reason": s.revoked_reason, "active": active,
            "ip": s.ip, "browser": s.browser, "os": s.os, "device_type": s.device_type, "screen": s.screen,
            "timezone": s.timezone, "language": s.language, "country": s.country, "city": s.city,
            "network_flag": s.network_flag, "user_agent": s.user_agent, "events": counts.get(s.id, 0),
        })
    return {"items": out}


@router.get("/admin/activity/alerts")
async def list_alerts(_: RequireActivityAdmin, db=Depends(get_db), limit: int = Query(200, le=1000)):
    rows = (await db.execute(select(SecurityAlert).order_by(SecurityAlert.created_at.desc()).limit(limit))).scalars().all()
    return {"items": [{"id": a.id, "time_ist": _ist(a.created_at), "kind": a.kind, "severity": a.severity,
                       "email": a.email, "ip": a.ip, "message": a.message, "notified": a.notified, "detail": a.detail} for a in rows],
            "delivery": "configured" if (settings.ALERT_WEBHOOK_URL or settings.ALERT_SMTP_HOST) else "not-configured"}


@router.get("/admin/activity/summary")
async def summary(_: RequireActivityAdmin, db=Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=1)
    by_cat = dict((await db.execute(select(AuditEvent.category, func.count()).where(AuditEvent.created_at >= since).group_by(AuditEvent.category))).all())
    emails = [r[0] for r in (await db.execute(select(distinct(AuditEvent.email)).where(AuditEvent.email.is_not(None)))).all()]
    return {"last_24h": by_cat, "emails": sorted(e for e in emails if e)}


@router.get("/admin/activity/export.csv")
async def export_csv(_: RequireActivityAdmin, db=Depends(get_db), email: str | None = None,
                     category: str | None = None, event: str | None = None, session_id: str | None = None,
                     date_from: str | None = None, date_to: str | None = None, anonymous: bool = False):
    f = _event_filters(email, category, event, session_id, date_from, date_to, anonymous)
    q = select(AuditEvent).where(and_(*f)) if f else select(AuditEvent)
    rows = (await db.execute(q.order_by(AuditEvent.created_at.desc()).limit(50000))).scalars().all()
    buf = io.StringIO()
    cols = ["time_ist", "category", "event", "email", "session_id", "path", "method", "status_code", "duration_ms",
            "ip", "country", "city", "network_flag", "browser", "os", "device_type", "screen", "timezone", "language",
            "referrer", "user_agent", "detail"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for e in rows:
        w.writerow(_row(e))
    name = f"activity-{datetime.now(IST).strftime('%Y%m%d-%H%M')}-IST.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
