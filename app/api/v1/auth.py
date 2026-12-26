"""Auth API: login, logout, register, me — delegates to AuthService."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from ...api.deps import CurrentUser, get_auth_service
from ...core.config import settings
from ...core.hosting import allowlist_enforced, device_facts, email_allowed, is_activity_admin, is_admin_email, tester_email_allowed
from ...core.pii_encryption import decrypt_pii
from ...core.security import create_access_token
from ...repositories.user_repository import SqlAlchemyUserRepository
from ...db.session import get_db
from ...schemas.album import UserCreate, UserResponse
from ...services import audit, sessions
from ...services.auth_service import AuthService

router = APIRouter()

RESTRICTED = "Access restricted"
TESTER_RESTRICTED = "Access is currently restricted to approved testers."


async def _promote_admin_email(db, user) -> None:
    """Accounts listed in ADMIN_EMAILS are stored with the ADMIN role."""
    if user is not None and is_admin_email(user.email) and (user.role or "").upper() != "ADMIN":
        user.role = "ADMIN"
        await db.commit()


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: str
    password: str
    # Optional device details sent by the browser for the activity log.
    fingerprint: str | None = None
    screen: str | None = None
    timezone: str | None = None
    language: str | None = None


def _set_cookie(response: Response, request: Request, token: str) -> None:
    secure = (request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
              or "https" in (request.headers.get("cf-visitor") or ""))
    response.set_cookie(
        sessions.SESSION_COOKIE, token,
        max_age=settings.SESSION_MAX_MINUTES * 60,
        httponly=True, secure=secure, samesite="strict", path="/",
    )


@router.post("/login", response_model=Token)
async def login(payload: LoginRequest, request: Request, response: Response,
                auth: AuthService = Depends(get_auth_service), db=Depends(get_db)):
    email = (payload.email or "").strip().lower()
    facts = device_facts(request, payload.model_dump())
    if not tester_email_allowed(email):
        await audit.record_event("auth", "login-blocked-not-tester", email=email[:200], path="/login", **facts)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=TESTER_RESTRICTED)
    if not email_allowed(email):
        await audit.record_event("auth", "login-blocked-not-allowed", email=email[:200], path="/login", **facts)
        asyncio.create_task(audit.check_failed_burst(email, facts["ip"], facts))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RESTRICTED)
    try:
        await auth.login(email, payload.password)
    except HTTPException:
        await audit.record_event("auth", "login-failed", email=email[:200], path="/login", **facts)
        asyncio.create_task(audit.check_failed_burst(email, facts["ip"], facts))
        raise
    user = await SqlAlchemyUserRepository(db).get_active_by_email(email)
    await _promote_admin_email(db, user)
    sess, still_active = await sessions.start_session(user, facts, payload.fingerprint)
    token = create_access_token(subject=user.id, extra_claims={"role": user.role, "sid": sess.id})
    _set_cookie(response, request, token)
    await audit.record_event("auth", "login-success", user_id=user.id, email=user.email, session_id=sess.id,
                             path="/login", **facts)
    if still_active:
        others = [{"ip": s.ip, "browser": s.browser, "os": s.os, "started": str(s.created_at)} for s in still_active]
        await audit.record_event("security", "concurrent-session-ended", user_id=user.id, email=user.email,
                                 session_id=sess.id, detail={"ended": others}, **facts)
        if any(s.ua_hash != sess.ua_hash or s.ip != sess.ip for s in still_active):
            asyncio.create_task(audit.raise_alert(
                "concurrent-session",
                f"{user.email} signed in on another device while a session was still active; the older session was ended.",
                email=user.email, ip=facts["ip"], detail={"new": facts, "ended": others}))
    fp = sess.fingerprint_hash
    asyncio.create_task(audit.check_sign_in(user.email, user.id, facts, fp))
    return Token(access_token=token)


@router.post("/logout")
async def logout(request: Request, response: Response):
    user, sess, _ = await sessions.resolve(request)
    if sess is not None:
        await sessions.end_session(sess.id, "signed out")
        await audit.record_event("auth", "logout", user_id=user.id if user else None,
                                 email=user.email if user else None, session_id=sess.id,
                                 **device_facts(request))
    response.delete_cookie(sessions.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.post("/register", response_model=UserResponse)
async def register(
    payload: UserCreate,
    request: Request,
    auth: AuthService = Depends(get_auth_service),
):
    if not tester_email_allowed(payload.email):
        await audit.record_event("auth", "register-blocked-not-tester", email=(payload.email or "")[:200],
                                 path="/register", **device_facts(request))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=TESTER_RESTRICTED)
    if allowlist_enforced():
        # Accounts on the test host are created by the owner only.
        await audit.record_event("auth", "register-blocked", email=(payload.email or "")[:200], path="/register",
                                 **device_facts(request))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RESTRICTED)
    return await auth.register(payload)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser):
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=decrypt_pii(user.full_name),
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


@router.get("/access")
async def access(user: CurrentUser):
    """What the signed-in browser may show (watermark text, Activity link)."""
    return {"email": user.email, "activity_admin": is_activity_admin(user), "restricted_host": allowlist_enforced()}
