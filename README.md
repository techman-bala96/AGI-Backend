# Backend – AI Album SaaS

## Database setup

**If you see "relation users does not exist" or 503 on signup:** run migrations first (see below), then start the API.

### Fix "Connection refused" / "password authentication failed"

1. **Start PostgreSQL** (port 5432).
2. **Create the database** (in `psql` or pgAdmin):
   ```sql
   CREATE DATABASE album_db;
   ```
3. **Copy `.env.example` to `.env`** and set your real PostgreSQL URL:
   ```env
   DATABASE_URL=postgresql+asyncpg://YOUR_USER:YOUR_PASSWORD@localhost:5432/album_db
   ```
   Use the same username/password you use to connect with `psql`. The default `user:password` in code does not exist on most installs.

4. **Check connection:**
   ```bash
   python scripts/check_db.py
   ```
5. **Create tables (required before using the API):**
   ```bash
   alembic upgrade head
   ```
6. **(Optional)** Seed event types and owner user:
   ```bash
   python -m scripts.init_db
   ```

Then start the API: `uvicorn app.main:app --reload`

**Note:** If your PostgreSQL does not have the [pgvector](https://github.com/pgvector/pgvector) extension, the migration still runs and uses `REAL[]` for embedding columns. For full AI/embedding features (face similarity, scene search), install pgvector on your Postgres server and run the migration again on a fresh DB, or add a migration to add the extension and alter columns to `vector`.
