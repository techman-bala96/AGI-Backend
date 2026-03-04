"""Create tables and seed event types. Run from backend dir: python -m scripts.init_db"""
import asyncio
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from app.db.session import engine
from app.models.models import Base, EventType


def _create_vector_ext(conn):
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


async def init():
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: _create_vector_ext(c))
        await conn.run_sync(Base.metadata.create_all)
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select
        r = await db.execute(select(EventType).limit(1))
        if r.scalar_one_or_none() is None:
            for name, slug, desc in [
                ("Wedding", "wedding", "Wedding ceremony and reception"),
                ("Engagement", "engagement", "Engagement shoot"),
                ("Baby Shower", "baby-shower", "Baby shower event"),
                ("Birthday", "birthday", "Birthday celebration"),
                ("Anniversary", "anniversary", "Anniversary"),
                ("Corporate", "corporate", "Corporate event"),
            ]:
                db.add(EventType(name=name, slug=slug, description=desc))
            await db.commit()
            print("Seeded event types.")
        # Seed owner user if none
        from app.models.models import User
        from app.core.security import get_password_hash
        u = await db.execute(select(User).where(User.email == "owner@example.com"))
        if u.scalar_one_or_none() is None:
            db.add(User(
                email="owner@example.com",
                hashed_password=get_password_hash("owner123"),
                role="OWNER",
                full_name="Studio Owner",
            ))
            await db.commit()
            print("Seeded owner user: owner@example.com / owner123")
    print("DB init done.")


if __name__ == "__main__":
    asyncio.run(init())
