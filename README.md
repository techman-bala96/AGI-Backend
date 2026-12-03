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
7. **(Optional)** Seed SAMPLE albums (Wedding, Reception, Engagement, Baby Shower, Valaikappu, Birthday, Corporate) with face roles + slot briefs:
   ```bash
   python -m scripts.seed_sample_albums
   # replace existing SAMPLE albums:
   python -m scripts.seed_sample_albums --force
   # after ATU `python -m scripts.seed_sample_templates`:
   python -m scripts.seed_sample_albums --from-atu
   ```
   Fixtures live under `fixtures/sample_albums/`. Inventory / load docs: project `docs/sample-albums-ready.md`.

Then start the API: `uvicorn app.main:app --reload`

### Admin template sets

Template sets are uploaded by an `ADMIN` user. Registration cannot create that role. The PSD reader is the template service (`ATU_BACKEND_PATH`, defaulting to a sibling `ATU-Backend` checkout).

```bash
export ATU_BACKEND_PATH=/path/to/ATU-Backend
export ADMIN_EMAIL=admin@example.com
export ADMIN_PASSWORD=admin-change-me
alembic upgrade head
python -m scripts.seed_template_sets --event wedding --look traditional --orientation landscape --size 15x28
uvicorn app.main:app --reload
```

Sign in as that admin (`POST /api/v1/auth/login`) and send the bearer token on `/api/v1/admin/template-sets`. Album generation uses a published set for the album's event, look, orientation, and size, and uses the built-in library only when no admin set is published.

**Note:** If your PostgreSQL does not have the [pgvector](https://github.com/pgvector/pgvector) extension, the migration still runs and uses `REAL[]` for embedding columns. For full AI/embedding features (face similarity, scene search), install pgvector on your Postgres server and run the migration again on a fresh DB, or add a migration to add the extension and alter columns to `vector`.
