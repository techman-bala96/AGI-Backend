"""Sign-in sessions for the secure test host.

A token carries a session id (sid). The session must exist, not be revoked,
not be past its hard expiry or idle timeout, belong to an allowed email and,
when device binding is on, come from the same browser it started on.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from ..core.config import settings
from ..core.hosting import email_allowed, fingerprint_hash, is_admin_email, tester_email_allowed
from ..core.security import decode_access_token
from ..db.session import AsyncSessionLocal
from ..models.models import AuthSession, User

SESSION_COOKIE = "agi_session"
_TOUCH_EVERY = timedelta(seconds=30)


def now() -> datetime:
    return datetime.now(timezone.utc)


def ua_hash(user_agent: str | None) -> str:
    return hashlib.sha256((user_agent or "").encode("utf-8")).hexdigest()


def new_session_id() -> str:
    return secrets.token_urlsafe(32)


def token_from_request(request) -> str | None:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.cookies.get(SESSION_COOKIE)


async def resolve(request) -> tuple[User | None, AuthSession | None, str]:
    """Return (user, session, reason). reason is 'ok' or why access failed.

    Cached on request.state so the middleware and route dependencies share one lookup.
    """
    cached = getattr(request.state, "auth_resolved", None)
    if cached is not None:
        return cached
    result = await _resolve(request)
    request.state.auth_resolved = result
    return result


async def _resolve(request):
    token = token_from_request(request)
    if not token:
        return None, None, "no-token"
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        return None, None, "bad-token"
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        return None, None, "bad-token"
    sid = payload.get("sid")
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.id == user_id, User.is_active == True))).scalar_one_or_none()  # noqa: E712
        if user is None:
            return None, None, "no-user"
        if not email_allowed(user.email) or not tester_email_allowed(user.email):
            return None, None, "not-allowed"
        if is_admin_email(user.email) and (user.role or "").upper() != "ADMIN":
            # ADMIN_EMAILS accounts act as admins on every request (template upload, template admin).
            from sqlalchemy.orm.attributes import set_committed_value
            set_committed_value(user, "role", "ADMIN")
        if not sid:
            if settings.ACCESS_ALLOWLIST_ENFORCED:
                return None, None, "no-session"
            return user, None, "ok"
        sess = (await db.execute(select(AuthSession).where(AuthSession.id == sid))).scalar_one_or_none()
        if sess is None or sess.user_id != user.id:
            return None, None, "no-session"
        t = now()
        if sess.revoked_at is not None:
            return None, sess, f"ended:{sess.revoked_reason or 'signed out'}"
        if sess.expires_at and sess.expires_at < t:
            await _revoke(db, sess, "expired")
            return None, sess, "ended:expired"
        idle = timedelta(minutes=settings.SESSION_IDLE_MINUTES)
        if sess.last_seen_at and t - sess.last_seen_at > idle:
            await _revoke(db, sess, "idle timeout")
            return None, sess, "ended:idle timeout"
        if settings.SESSION_BIND_DEVICE:
            ua = request.headers.get("user-agent", "")
            fp = request.headers.get("x-client-fp")
            if ua_hash(ua) != sess.ua_hash:
                await _revoke(db, sess, "different device")
                return None, sess, "ended:different device"
            if fp is not None and sess.fingerprint_hash and fingerprint_hash(fp, ua) != sess.fingerprint_hash:
                await _revoke(db, sess, "different device")
                return None, sess, "ended:different device"
        if not sess.last_seen_at or t - sess.last_seen_at > _TOUCH_EVERY:
            sess.last_seen_at = t
            await db.commit()
        return user, sess, "ok"


async def _revoke(db, sess: AuthSession, reason: str) -> None:
    sess.revoked_at = now()
    sess.revoked_reason = reason
    await db.commit()


async def start_session(user: User, facts: dict, client_fp: str | None) -> tuple[AuthSession, list[AuthSession]]:
    """Create a session and end every other active session of this user.

    Returns (new_session, sessions_that_were_still_active).
    """
    t = now()
    ua = facts.get("user_agent") or ""
    sess = AuthSession(
        id=new_session_id(),
        user_id=user.id,
        email=user.email,
        last_seen_at=t,
        expires_at=t + timedelta(minutes=settings.SESSION_MAX_MINUTES),
        fingerprint_hash=fingerprint_hash(client_fp, ua),
        ua_hash=ua_hash(ua),
        **{k: facts.get(k) for k in ("ip", "user_agent", "browser", "os", "device_type", "screen", "timezone", "language", "country", "city", "network_flag")},
    )
    async with AsyncSessionLocal() as db:
        idle_cut = t - timedelta(minutes=settings.SESSION_IDLE_MINUTES)
        active = (await db.execute(select(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None),
            AuthSession.last_seen_at >= idle_cut,
        ))).scalars().all()
        await db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=t, revoked_reason="replaced by a newer sign-in")
        )
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
    return sess, list(active)


async def end_session(sid: str, reason: str = "signed out") -> None:
    async with AsyncSessionLocal() as db:
        sess = (await db.execute(select(AuthSession).where(AuthSession.id == sid))).scalar_one_or_none()
        if sess and sess.revoked_at is None:
            await _revoke(db, sess, reason)
