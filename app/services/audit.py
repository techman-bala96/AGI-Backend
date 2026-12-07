"""Activity log and security alerts for the secure test host.

Every write uses its own short database session so logging never breaks or
slows the request that triggered it beyond one insert.
"""
from __future__ import annotations

import asyncio
import json
import logging
import smtplib
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy import func, select

from ..core.config import settings
from ..db.session import AsyncSessionLocal
from ..models.models import AuditEvent, AuthSession, SecurityAlert

logger = logging.getLogger(__name__)

_EVENT_FIELDS = {c.name for c in AuditEvent.__table__.columns} - {"id", "created_at"}


async def record_event(category: str, event: str, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in _EVENT_FIELDS}
    try:
        async with AsyncSessionLocal() as db:
            db.add(AuditEvent(category=category, event=event, **data))
            await db.commit()
    except Exception as exc:  # never fail the request because of logging
        logger.warning("activity log write failed: %s", exc)


# ----- alert delivery --------------------------------------------------------------
def _deliver(subject: str, body: str) -> str:
    """Pluggable notifier. Returns a short delivery status for the alert row."""
    results = []
    if settings.ALERT_WEBHOOK_URL:
        try:
            req = urllib.request.Request(
                settings.ALERT_WEBHOOK_URL,
                data=json.dumps({"subject": subject, "text": body}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=8).read()
            results.append("webhook sent")
        except Exception as exc:
            results.append(f"webhook failed: {exc.__class__.__name__}")
    if settings.ALERT_SMTP_HOST and settings.ALERT_EMAIL_TO:
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = settings.ALERT_SMTP_FROM or settings.ALERT_SMTP_USER
            msg["To"] = settings.ALERT_EMAIL_TO
            msg.set_content(body)
            with smtplib.SMTP(settings.ALERT_SMTP_HOST, settings.ALERT_SMTP_PORT, timeout=10) as smtp:
                smtp.starttls()
                if settings.ALERT_SMTP_USER:
                    smtp.login(settings.ALERT_SMTP_USER, settings.ALERT_SMTP_PASSWORD)
                smtp.send_message(msg)
            results.append("email sent")
        except Exception as exc:
            results.append(f"email failed: {exc.__class__.__name__}")
    return "; ".join(results) or "not-configured (shown on Activity page only)"


async def raise_alert(kind: str, message: str, *, email: str | None = None, ip: str | None = None,
                      severity: str = "warning", detail: dict | None = None, dedupe_minutes: int = 10) -> None:
    try:
        async with AsyncSessionLocal() as db:
            since = datetime.now(timezone.utc) - timedelta(minutes=dedupe_minutes)
            q = select(func.count()).select_from(SecurityAlert).where(
                SecurityAlert.kind == kind, SecurityAlert.created_at >= since,
                SecurityAlert.email.is_(email) if email is None else SecurityAlert.email == email,
                SecurityAlert.ip.is_(ip) if ip is None else SecurityAlert.ip == ip,
            )
            if (await db.execute(q)).scalar_one():
                return
            alert = SecurityAlert(kind=kind, severity=severity, email=email, ip=ip, message=message, detail=detail)
            db.add(alert)
            await db.commit()
            await db.refresh(alert)
            status = await asyncio.to_thread(_deliver, f"[Album Generation Intelligence] {kind}", f"{message}\n\n{json.dumps(detail or {}, default=str, indent=2)}")
            alert.notified = status[:250]
            await db.commit()
    except Exception as exc:
        logger.warning("alert write failed: %s", exc)


# ----- checks run on sign-in ------------------------------------------------------
async def check_sign_in(user_email: str, user_id: int, facts: dict, fp_hash: str) -> None:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(AuthSession.fingerprint_hash, AuthSession.country, AuthSession.city)
            .where(AuthSession.user_id == user_id)
            .order_by(AuthSession.created_at.desc()).limit(200)
        )).all()
    previous = rows[1:]  # the newest row is the session just created
    if not previous:
        await raise_alert("first-sign-in", f"{user_email} signed in for the first time ({facts.get('browser')} on {facts.get('os')}).",
                          email=user_email, ip=facts.get("ip"), severity="info", detail=facts, dedupe_minutes=0)
        return
    if fp_hash not in {r[0] for r in previous}:
        await raise_alert("new-device", f"{user_email} signed in from a new device: {facts.get('browser')} on {facts.get('os')} ({facts.get('device_type')}).",
                          email=user_email, ip=facts.get("ip"), detail=facts, dedupe_minutes=0)
    loc = (facts.get("country"), facts.get("city"))
    if loc[0] and loc[0] != "local" and loc not in {(r[1], r[2]) for r in previous}:
        await raise_alert("new-location", f"{user_email} signed in from a new location: {loc[1] or '?'}, {loc[0]}.",
                          email=user_email, ip=facts.get("ip"), detail=facts, dedupe_minutes=0)
    if facts.get("network_flag") == "tor":
        await raise_alert("tor-network", f"{user_email} signed in through the Tor network.", email=user_email,
                          ip=facts.get("ip"), severity="high", detail=facts)


async def check_failed_burst(email: str | None, ip: str, facts: dict) -> None:
    since = datetime.now(timezone.utc) - timedelta(minutes=10)
    async with AsyncSessionLocal() as db:
        n = (await db.execute(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.category == "auth",
                AuditEvent.event.in_(("login-failed", "login-blocked-not-allowed")),
                AuditEvent.created_at >= since,
                AuditEvent.ip == ip,
            )
        )).scalar_one()
    if n >= 5:
        await raise_alert("failed-sign-in-burst", f"{n} failed or blocked sign-in attempts from {ip} in 10 minutes (last email tried: {email}).",
                          email=None, ip=ip, severity="high", detail=facts)
