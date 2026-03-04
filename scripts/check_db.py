"""
Check PostgreSQL connection. Run from backend: python scripts/check_db.py
Helps diagnose "Connection refused" or "password authentication failed".
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

async def main():
    from app.core.config import settings
    url = settings.DATABASE_URL
    # Hide password in print
    if "@" in url:
        parts = url.split("@", 1)
        if "//" in parts[0]:
            user_part = parts[0].split("//", 1)[1]
            if ":" in user_part:
                user = user_part.split(":")[0]
                safe = parts[0].split(":")[0] + ":***@" + parts[1]
            else:
                safe = url
        else:
            safe = url
    else:
        safe = url
    print("DATABASE_URL (masked):", safe)
    print()

    try:
        import asyncpg
        # Parse for asyncpg: postgresql+asyncpg://user:pass@host:port/dbname
        if "+asyncpg" in url:
            url_clean = url.replace("postgresql+asyncpg://", "postgresql://")
        else:
            url_clean = url
        conn = await asyncpg.connect(url_clean)
        await conn.close()
        print("OK: Connected to PostgreSQL successfully.")
        print("Next: run  alembic upgrade head")
        return 0
    except Exception as e:
        err = str(e).strip()
        print("Connection FAILED:", err)
        print()
        if "Connection refused" in err or "10061" in err:
            print("--> PostgreSQL is not running or not accepting TCP on port 5432.")
            print("    1. Start PostgreSQL (e.g. start service, or: pg_ctl start, or Docker).")
            print("    2. Ensure it listens on localhost:5432.")
        if "password authentication failed" in err or "FATAL" in err:
            print("--> Wrong username or password in DATABASE_URL.")
            print("    1. In backend/.env set DATABASE_URL to your real PostgreSQL credentials.")
            print("    2. Example: DATABASE_URL=postgresql+asyncpg://postgres:YOUR_PASSWORD@localhost:5432/album_db")
            print("    3. Create the database if needed: in psql run  CREATE DATABASE album_db;")
        return 1

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
