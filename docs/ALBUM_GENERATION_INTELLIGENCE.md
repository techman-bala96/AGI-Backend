# Album Generation Intelligence

Template-based album design for events. An admin (or any user) prepares a template set once; every album then follows the same eight steps, from choosing the event to exporting print files.

This document covers the flows, how slots are read from a PSD, the slot info format (`placing | rule | edit`), the rule-based fill, the template colour, template creation and privacy, the Template Creator, the Photo Editor, and a step-by-step local run on Windows with WSL.

---

## 1. Flows

### 1.1 Template setup (admin)

| Step | Page | What happens |
|---|---|---|
| 1. Event & categories | `/admin/template-sets/new` | Pick the event (Wedding, Birthday, …) and its categories (Muhurtham, Couple, Family, Rituals, …). |
| 2. Upload plain PSDs | same page, stage 2 | Name, orientation, size, and the plain PSD files (one PSD per sheet). Each file is checked; problems are listed per file. |
| 3. Verify slot info | `/admin/template-sets/{id}/rules` | The clean PSD design is shown per sheet. Hover or click a slot to see its outline (outer edge only) and its slot info in the side panel. Edit, import or export slot info (JSON/CSV). |
| 4. Template set ready | same page, **Mark ready** | The set is published and shows up for albums of that event. |

The event and categories are stored on the set (`template_sets.event_slug`, `template_sets.categories`) and can be changed later with **Set details** (`PUT /api/v1/admin/template-sets/{id}/tags`).

### 1.2 Album (user), eight steps

| # | Step | Page | What happens |
|---|---|---|---|
| 1 | Event & categories | `/events` | Choose the event and the categories this album covers; name the album. |
| 2 | Register | `/faces` | People with a relation label (Bride, Groom, Mother, Friend, …) and an optional face photo; objects and places (stage, mandapam, venue, thaali, …). |
| 3 | Choose template | `/templates` | Ready sets for the event, with sets that match the chosen categories first. A user's own private sets are tagged "My template". |
| 4 | Configure slots | `/slots` | Click a slot on the template sheet; set who goes in it and how many. Saved per album, the template stays untouched. |
| 5 | Upload photos | `/upload` | Event photos, uploaded in parts. |
| 6 | Rule-based fill | `/fill` | One click fills every slot from the slot info and the registered people/objects; slots that need a look are listed. |
| 7 | Edit | `/editor` | Photo Editor (section 8): move, zoom, rotate, adjust light and colour, swap photos. |
| 8 | Review & export | `/review`, `/export` | Template colour (section 6), flagged slots, then export. |

Screens: see `docs/screens/` in the frontend repository (01 to 10).

---

## 2. Slots from a PSD

### 2.1 Detection
Every photo layer in the PSD becomes a slot (`slot-<layer-name>`), with its bounding box in canvas pixels (`bbox`) and as fractions of the canvas (`bbox_norm`). Masks are read from the layer's vector mask or raster mask (`mask_type`: `vector`, `alpha`, `shape`).

### 2.2 Visible shapes
A slot's real shape is often not its bounding box: pills, rounded frames, and slots partly covered by other slots or design layers. For each slot the app computes, from the PSD:

- `outline`: the slot's own shape;
- `path`: the part that is visible on the finished design (outline minus what lies on top);
- `shown`: the visible part used for the hover/selection outline;
- `stack`: drawing order; `hidden`: fully covered.

Paths are SVG paths in canvas percent, cached next to the stored PSD (`app/services/slot_visibility.py`). The preview shows only the clean PSD design. The outline appears only for the slot under the pointer or the selected slot, drawn on that slot's outer edge, never into the gaps between slots.

### 2.3 Split slots
One PSD layer can show as several separate pieces (for example one layer seen through eight pill-shaped windows). Such a layer is split into one slot per piece (`split_from` names the original layer), so every pill gets its own photo and its own slot info (`app/services/slot_split.py`). The golden wedding set has 38 slots over 5 sheets: 2, 7, 9, 15 (8 of them split pills), 5.

### 2.4 Slot info: `placing | rule | edit`
Each slot carries one line of slot info, read from the PSD layer name or text, set by the admin, or overridden per album:

```
placing: couple walking (wide pill) | rule: bride+groom(2) | edit: natural
```

- **placing**: the kind of shot and its framing. Framing words map to a face-size band: `full body`, `upper body`, `close`/`close-up`. Shot words give the series (thaali, saptapadi, kanya, ritual, mandap, venue, family, friends, couple, groom, bride).
- **rule**: who and how many. Roles: `bride`, `groom`, `bday` (birthday person), `fam`, `frd`, `nbr`, `col`, `priest`, plus `role:relation` (a registered relation) and `obj:label` (a registered object or place). The count is `(n)` or `(min-max)`.
- **edit**: `natural`, `warm tone` or `b&w`, applied after the photo is placed.

Where the effective value comes from (shown in the panel): album override → admin edit → PSD layer.

---

## 3. Rule-based fill

Code: `app/services/fill_assign.py`, `app/services/layer_info_fill.py`, `app/services/slot_shape.py`, `app/services/album_workflow_service.py`.

1. **Slots**: each album slot gets its effective slot info (rule → required people and face count; placing → series and framing band; edit → preset) and its **visible-shape mask** (`slot_shape.slot_masks`): the PSD visible path, or the Template Creator path, converted to a polygon in slot units. Pills and split slots are clipped to their real shape, not the box.
2. **Photos**: what the app knows about each photo, and nothing from its file name: detected faces, the registered people matched in it, the objects/places tagged on it, and labels from image analysis when available. A photo's series comes from those (`photo_series`): a tagged object or place first (Thaali → thaali, Mandap → mandap), then the people (bride + groom → couple, family members → family, friends → friends, groom alone → groom).
3. **Gate**: hard rules first. A portrait slot needs a portrait photo, a horizontal slot a horizontal photo, a people slot never takes a photo with nobody in it, and the crop must not cut a head or put a head outside the visible mask.
4. **Score**: required people present (main people weigh most), face count within the rule, same series (+220, other series −90), framing band (+40), quality, and penalties for unregistered faces and low resolution.
5. **Assign**: one global minimum-cost assignment (Hungarian method) over all slots and photos. Photos are never reused. A slot with slot info is not left empty while a usable photo remains: a photo that fails only on a crop/mask check, or a people photo in a place slot when nothing says what the photo shows, is used as a flagged **least-bad fill**.
6. **Crop** (`cover_crop`): the largest crop with the slot's aspect (cover), placed so every face sits inside with headroom; it shrinks (94%, 88%, 80%, 72%) only when a head would fall outside the visible shape. This matches the golden output, whose crops are the full cover crop in almost every slot. If no cover crop works, the mask-safe crop is used.
7. **Result per slot**: `instructions.fill = {match, missing, warning, placing, series}`, the edit preset, and the crop. Flagged slots are listed on the Fill and Review pages.

### 3.1 Golden verification
`scripts/golden_verification.py` runs the engine on the golden input photos against the app's own golden template set and writes `report-v2.md` and `result-v2.json` (no images). Results from the latest run:

| Measure | Result |
|---|---|
| Slots clipped to their visible shape | 36 of 38 (the other 2 are plain rectangles) |
| Mask overlap with the golden visible polygons (IoU) | 0.989 average, 0.978 on the polygon slots |
| Crop overlap with the golden crop (IoU) | 0.535 with the old tight crop, 0.868 with the new cover crop |
| Crop area as a share of the photo | golden 0.741, old 0.410, new 0.754 |
| Same photo as golden, nothing registered (each sheet's own photos / all photos) | 20/38, 13/38, with no empty slots |
| Same photo as golden, people and objects registered and tagged (simulated) | 30/38, 24/38, with no empty slots |

With nothing registered, the engine can only use face counts, shapes and framing, so place shots (venue, mandap) and ritual series cannot be told apart. Registering the people and objects/places in step 2 is what lets the fill pick the right series.

---

## 4. Template colour (RGB tint)

Templates start plain. On Review, the user picks a template colour: **Plain original**, **Mild grey #E5E7EB**, **Soft ivory #F5F0E6**, **Warm sand #E9DCC9**, **Charcoal #3A3A3C**, or any custom colour (R/G/B sliders or the colour picker). The colour is laid over the template design only; the photo slots are masked out, so photos keep their own colour. It is stored in `albums.background_config` and used by the export.

---

## 5. Template creation and privacy

- Admins and users can create template sets, by PSD upload or with the Template Creator.
- `template_sets.owner_user_id` records the creator. `template_sets.visibility` is `global` for sets made by an admin and `private` for sets made by a user.
- A private set is visible only to its owner: list, detail, thumbnails, slot layout and choosing it for an album all return "not found" for anyone else, admins included.
- Endpoints: `POST /api/v1/template-sets/mine` (any signed-in user; form fields `name`, `event`, `categories`, `orientation`, `size`, optional `design` JSON and PSD `files`), `GET /api/v1/template-sets/ready?event=&categories=`, `GET /api/v1/template-sets/{id}/slots`.
- Migration: `alembic/versions/007_template_set_categories.py` adds `categories`, `visibility` and `owner_user_id`.

Privacy check (local run): the owner could open, list and use the private set; another user and the admin got 404 on detail, slots, thumbnail and template selection, and the set was not in their lists. The golden admin set stayed visible to everyone.

---

## 6. Template Creator (`/template-editor`)

- **Canvas**: sheet sizes (15×28, 12×36, 12×30, 12×24 in at 300 dpi), centre fold, bleed and safe guides, snap to grid, zoom and fit.
- **Layers**: add, reorder, rename, show/hide, lock, duplicate, delete; opacity and blend mode per layer.
- **Slot layers**: rectangle, rounded, pill, ellipse; radius, stroke, shadow; and the slot info inspector (placing, rule, edit).
- **Text layers**: font, size, weight, colour, letter spacing, alignment, rotation.
- **Shape and background layers**: solid colour, gradient, any RGB colour.
- **Transform**: X, Y, W, H, rotation, flip, align (6 ways) and distribute.
- **History**: undo/redo (Ctrl+Z / Ctrl+Y), duplicate (Ctrl+D), delete.
- **Save as template set**: the design is stored as `<name>.design.json` with a clean preview. Each slot's shape becomes its visible path, so the fill clips photos to it. Admin designs are global, user designs private.

![Template Creator](screens/09-template-creator.png)

---

## 7. Photo Editor (`/editor`)

- **Transform**: drag to move, wheel or slider to zoom, rotate, 90° turns, flip horizontal/vertical, reset fit, swap photo from the album's photos.
- **Light**: exposure, brightness, contrast, highlights, shadows, whites, blacks.
- **Colour**: saturation, vibrance, temperature, tint, red/green/blue balance; presets Natural, Warm, Cool, Cinematic, B&W, Sepia.
- **Detail**: sharpen, blur, vignette, opacity, blend mode.
- **Tools**: before/after, undo/redo, reset adjustments, copy and paste adjustments between slots, save (stored on the slot: crop, rotation and edit settings; the original file is never changed).

![Photo Editor](screens/10-photo-editor.png)

---

## 8. Local run on Windows (WSL)

The setup below uses its own ports and container names: Postgres `agi-pg` on **5440**, Redis `agi-redis` on **6390**, API on **8731**, web on **3731**. It does not touch any existing containers (for example `iml-*` minio/mysql) or a Redis already on 6379.

### 8.1 Prerequisites
- Git, Node 22, Python 3.11 on Windows (or inside WSL).
- Docker running through WSL.

### 8.2 Database and Redis (dedicated containers)
```powershell
docker run -d --name agi-pg -p 5440:5432 ^
  -e POSTGRES_USER=agi -e POSTGRES_PASSWORD=choose-a-local-password -e POSTGRES_DB=agi ^
  -v agi-pg-data:/var/lib/postgresql/data pgvector/pgvector:pg16
docker run -d --name agi-redis -p 6390:6379 redis:7-alpine
```
Check: `docker ps --filter name=agi-` lists only these two.

### 8.3 API
```powershell
git clone <AGI-Backend repo url>
cd AGI-Backend
git checkout feature/slot-layer-info
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
Create `AGI-Backend\.env` (never commit it):
```
ENV=development
DATABASE_URL=postgresql+asyncpg://agi:choose-a-local-password@127.0.0.1:5440/agi
REDIS_URL=redis://127.0.0.1:6390/0
STORAGE_BACKEND=local
PUBLIC_BASE_URL=http://127.0.0.1:8731
SECRET_KEY=any-long-random-string
ADMIN_EMAILS=you@example.com
```
```powershell
python -m scripts.init_db                 # tables, extensions, event types
python scripts/provision_test_users.py    # creates the admin account; prints its password once
uvicorn app.main:app --host 127.0.0.1 --port 8731
```
For a database that already exists, apply new columns with `alembic upgrade head`.

### 8.4 Web
```powershell
git clone <AGI-Frontend repo url>
cd AGI-Frontend
git checkout feature/slot-layer-info
npm ci
# The browser calls the API on the same origin (/api/v1); Next.js forwards it to the backend.
# An absolute API URL is blocked by the Content-Security-Policy (connect-src 'self').
Set-Content .env.local "NEXT_PUBLIC_API_URL=/api/v1`nBACKEND_INTERNAL_URL=http://127.0.0.1:8731"
npm run build
npm run start -- -p 3731 -H 127.0.0.1   # production; use npm run dev only while developing
```
Open http://127.0.0.1:3731, sign in with the admin account, then: New template set → event & categories → upload the plain PSDs → verify slot info → Mark ready. Then New album and follow the eight steps.

### 8.5 Stop and clean up
```powershell
docker stop agi-pg agi-redis
docker rm agi-pg agi-redis          # optional; data stays in the agi-pg-data volume
```

### 8.6 Notes
- `PUBLIC_BASE_URL` must be the API address the browser uses, or photo uploads will go to the wrong port.
- Sign-in is rate limited (8 per minute by default).
- Golden verification: `AGI_GOLDEN_OUT=<folder> python scripts/golden_verification.py` (needs the golden dataset folder and the golden template set in the database).
