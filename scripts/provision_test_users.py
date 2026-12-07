"""Create or refresh accounts for the secure test host.

Reads ALLOWED_EMAILS (testers) and ADMIN_EMAILS (owner/admin) from the
environment. New accounts get a random password that is printed once.
Existing accounts keep their password unless --reset is given.

    python scripts/provision_test_users.py            # create missing accounts
    python scripts/provision_test_users.py --reset    # new passwords for everyone listed
"""
import asyncio
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select  # noqa: E402

from app.core.hosting import admin_emails, _split  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.security import get_password_hash  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.models.models import User  # noqa: E402


async def main(reset: bool) -> None:
    testers = _split(settings.ALLOWED_EMAILS)
    admins = admin_emails()
    if not testers and not admins:
        print("ALLOWED_EMAILS and ADMIN_EMAILS are empty; nothing to do.")
        return
    async with AsyncSessionLocal() as db:
        for email in sorted(admins | testers):
            role = "ADMIN" if email in admins else "OWNER"
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            password = None
            if user is None:
                password = secrets.token_urlsafe(12)
                user = User(email=email, hashed_password=get_password_hash(password), role=role, is_active=True)
                db.add(user)
                state = "created"
            else:
                user.is_active = True
                if user.role not in ("ADMIN",) and role == "ADMIN":
                    user.role = "ADMIN"
                state = "exists"
                if reset:
                    password = secrets.token_urlsafe(12)
                    user.hashed_password = get_password_hash(password)
                    state = "password reset"
            await db.commit()
            print(f"{email:40s} role={role:6s} {state:15s} password={password or '(unchanged)'}")


if __name__ == "__main__":
    asyncio.run(main("--reset" in sys.argv))
