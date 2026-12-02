#!/usr/bin/env python3
"""
Seed SAMPLE albums ready for core-mechanism demos.

Creates one album per event type (Wedding, Reception, Engagement, Baby Shower,
Valaikappu, Birthday, Corporate) with:
  1. Template slots from ATU blueprint fixtures (instruction_text + slot_brief)
  2. Face registrations with event-appropriate role_pack roles + crop_previews
  3. SlotRules / briefing derived from slot_brief (atu-slot-brief-v1)

Prefers offline fixtures under fixtures/sample_albums/*.json (same contract as
ATU-Backend sample templates). Optionally can pull live ATU templates when
--from-atu is set and ATU is reachable.

Usage (from AGI-Backend root, DB up):
  python -m scripts.init_db
  python -m scripts.seed_sample_albums
  python -m scripts.seed_sample_albums --force
  python -m scripts.seed_sample_albums --from-atu   # after ATU seed_sample_templates
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text

from app.core.pii_encryption import encrypt_pii
from app.core.security import get_password_hash
from app.db.session import AsyncSessionLocal, Base, engine
from app.models.models import (
    Album,
    AlbumRolePack,
    EventType,
    IdentityRegistration,
    Sheet,
    Slot,
    SlotRule,
    Template,
    TemplateSheet,
    User,
)
from app.repositories.role_pack_repository import SqlAlchemyRolePackRepository
from app.services.role_pack_seed import EVENT_TYPE_SEEDS
from app.services.role_pack_service import RolePackService
from app.services.slot_brief import build_slot_instructions, rule_fields_from_instructions

FIXTURES = ROOT / "fixtures" / "sample_albums"
SAMPLE_TITLE_PREFIX = "SAMPLE —"


def _placeholder_crop(label: str, role_key: str) -> list[dict[str, Any]]:
    """Visible face-registry crop stub (SVG data URL) so Faces step is not label-only."""
    safe = (label or role_key or "?").replace("<", "")[:24]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96">'
        f'<rect width="96" height="96" fill="#3d4450"/>'
        f'<circle cx="48" cy="36" r="18" fill="#c9b27a"/>'
        f'<text x="48" y="78" text-anchor="middle" fill="#eee" font-size="10">{safe}</text>'
        f"</svg>"
    )
    import base64

    b64 = base64.b64encode(svg.encode()).decode()
    return [
        {
            "key": f"sample-{role_key}",
            "bbox": [0.2, 0.1, 0.6, 0.7],
            "preview_url": f"data:image/svg+xml;base64,{b64}",
            "source": "sample_fixture",
        }
    ]


async def _ensure_schema() -> None:
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    except Exception:
        pass
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        print(f"create_all warning: {exc}")


async def _ensure_event_types_and_packs(db) -> dict[str, EventType]:
    existing = (await db.execute(select(EventType))).scalars().all()
    by_slug = {e.slug: e for e in existing}
    for name, slug, desc, pack_slug in EVENT_TYPE_SEEDS:
        if slug not in by_slug:
            et = EventType(
                name=name,
                slug=slug,
                description=desc,
                default_role_pack_slug=pack_slug,
            )
            db.add(et)
            await db.flush()
            by_slug[slug] = et
        elif not getattr(by_slug[slug], "default_role_pack_slug", None):
            by_slug[slug].default_role_pack_slug = pack_slug
    await db.commit()
    packs = SqlAlchemyRolePackRepository(db)
    created = await RolePackService(packs).ensure_seeded()
    if created:
        print(f"Seeded {created} role packs")
    return by_slug


async def _ensure_owner(db) -> User:
    r = await db.execute(select(User).where(User.email == "owner@example.com"))
    user = r.scalar_one_or_none()
    if user:
        return user
    user = User(
        email="owner@example.com",
        hashed_password=get_password_hash("owner123"),
        role="OWNER",
        full_name="Studio Owner",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    print("Seeded owner@example.com / owner123")
    return user


def _frames_from_blueprint(blueprint: dict[str, Any]) -> list[dict[str, Any]]:
    canvas_w = float((blueprint.get("canvas") or {}).get("width") or 1)
    canvas_h = float((blueprint.get("canvas") or {}).get("height") or 1)
    frames: list[dict[str, Any]] = []
    for idx, slot in enumerate(blueprint.get("slots") or []):
        bbox = slot.get("bbox") or {}
        bbox_norm = slot.get("bbox_norm") or {}
        x_pct = float(bbox_norm.get("x", (float(bbox.get("x", 0)) / canvas_w))) * 100.0
        y_pct = float(bbox_norm.get("y", (float(bbox.get("y", 0)) / canvas_h))) * 100.0
        w_pct = float(bbox_norm.get("w", (float(bbox.get("w", 0)) / canvas_w))) * 100.0
        h_pct = float(bbox_norm.get("h", (float(bbox.get("h", 0)) / canvas_h))) * 100.0
        instructions = build_slot_instructions(
            instruction_text=slot.get("instruction_text"),
            slot_brief=slot.get("slot_brief") if isinstance(slot.get("slot_brief"), dict) else None,
            slot_name=slot.get("slot_name"),
        )
        frames.append(
            {
                "slot_id": slot.get("slot_name", f"slot_{idx}"),
                "x_pct": x_pct,
                "y_pct": y_pct,
                "w_pct": w_pct,
                "h_pct": h_pct,
                "z_index": int(slot.get("z_index", idx)),
                "instructions": instructions,
            }
        )
    return frames


async def _apply_template_offline(
    db,
    album: Album,
    fixture: dict[str, Any],
) -> Template:
    blueprint = fixture["blueprint"]
    frames = _frames_from_blueprint(blueprint)
    template = Template(
        event_type_id=album.event_type_id,
        orientation=album.orientation,
        sheet_size=album.album_size,
        min_sheets=1,
        max_sheets=999,
        preview_image_url=None,
        template_json={
            "source": "ATU_SAMPLE_FIXTURE",
            "atu_template_id": fixture.get("atu_template_id") or fixture.get("id"),
            "style_tags": [fixture.get("style_type")] if fixture.get("style_type") else [],
            "sheets": [{"sheet_index": 0, "frames": frames}],
            "convention_version": "atu-slot-brief-v1",
        },
        version="psd-blueprint-v1",
        is_public=True,
        owner_id=album.user_id,
    )
    db.add(template)
    await db.flush()
    db.add(
        TemplateSheet(
            template_id=template.id,
            sheet_index=0,
            layout_json={"frames": frames},
        )
    )
    album.template_id = template.id
    album.status = "CONFIGURING_TEMPLATE_SELECTED"

    for i in range(album.sheet_count or 1):
        sheet = Sheet(album_id=album.id, order=i, layout_json={"frames": frames})
        db.add(sheet)
        await db.flush()
        for j, frame in enumerate(frames):
            instructions = frame.get("instructions") or {}
            slot = Slot(
                sheet_id=sheet.id,
                slot_id_in_layout=frame.get("slot_id", f"slot_{j}"),
                x_pct=float(frame.get("x_pct", 0)),
                y_pct=float(frame.get("y_pct", 0)),
                width_pct=float(frame.get("w_pct", 100)),
                height_pct=float(frame.get("h_pct", 100)),
                z_index=int(frame.get("z_index", j)),
                instructions=instructions,
            )
            db.add(slot)
            await db.flush()
            fields = rule_fields_from_instructions(instructions)
            db.add(
                SlotRule(
                    slot_id=slot.id,
                    must_include_roles=fields["must_include_roles"] or None,
                    must_exclude_roles=fields["must_exclude_roles"] or None,
                    min_faces=fields["min_faces"],
                    max_faces=fields["max_faces"],
                    pose_type=fields["pose_type"],
                    required_objects=fields["required_objects"] or None,
                    scene_type=instructions.get("scene_type"),
                    chapter=instructions.get("chapter"),
                    priority=j,
                    min_quality_score=0.12,
                )
            )
    await db.flush()
    return template


async def _register_identities(db, album: Album, identities: list[dict[str, Any]], pack) -> None:
    role_by_key = {r.key: r for r in (pack.roles if pack else [])}
    for spec in identities:
        rk = (spec.get("role_key") or "").strip().lower()
        role = role_by_key.get(rk)
        ident = IdentityRegistration(
            album_id=album.id,
            label=encrypt_pii(spec.get("label") or rk) or spec.get("label") or rk,
            role_key=rk or None,
            role_pack_role_id=role.id if role else None,
            group_key=spec.get("group_key") or (role.group_key if role else None),
            side=spec.get("side") if spec.get("side") is not None else (role.side if role else None),
            crop_previews=_placeholder_crop(spec.get("label") or "", rk),
            face_embeddings_avg=None,
            sample_image_ids=[],
        )
        db.add(ident)
    await db.flush()


async def _sync_rules(db, album_id: int) -> int:
    idents = (
        await db.execute(
            select(IdentityRegistration).where(IdentityRegistration.album_id == album_id)
        )
    ).scalars().all()
    role_to_ids: dict[str, list[int]] = {}
    for ident in idents:
        key = (ident.role_key or "").strip().lower()
        if key:
            role_to_ids.setdefault(key, []).append(ident.id)

    sheets = (
        await db.execute(select(Sheet).where(Sheet.album_id == album_id).order_by(Sheet.order))
    ).scalars().all()
    updated = 0
    for sheet in sheets:
        slots = (
            await db.execute(select(Slot).where(Slot.sheet_id == sheet.id).order_by(Slot.z_index))
        ).scalars().all()
        for slot in slots:
            rule = (
                await db.execute(select(SlotRule).where(SlotRule.slot_id == slot.id))
            ).scalars().first()
            ins = slot.instructions if isinstance(slot.instructions, dict) else {}
            include_roles = list(
                (rule.must_include_roles if rule and rule.must_include_roles else None)
                or ins.get("must_include_roles")
                or []
            )
            exclude_roles = list(
                (rule.must_exclude_roles if rule and rule.must_exclude_roles else None)
                or ins.get("must_exclude_roles")
                or []
            )
            include_ids = [iid for r in include_roles for iid in role_to_ids.get(r, [])]
            exclude_ids = [iid for r in exclude_roles for iid in role_to_ids.get(r, [])]
            if rule:
                rule.must_include = include_ids or None
                rule.must_not_include = exclude_ids or None
                updated += 1
    return updated


async def _delete_sample_album(db, album: Album) -> None:
    sheets = (await db.execute(select(Sheet).where(Sheet.album_id == album.id))).scalars().all()
    for sheet in sheets:
        slots = (await db.execute(select(Slot).where(Slot.sheet_id == sheet.id))).scalars().all()
        for slot in slots:
            rule = (
                await db.execute(select(SlotRule).where(SlotRule.slot_id == slot.id))
            ).scalars().first()
            if rule:
                await db.delete(rule)
            await db.delete(slot)
        await db.delete(sheet)
    idents = (
        await db.execute(
            select(IdentityRegistration).where(IdentityRegistration.album_id == album.id)
        )
    ).scalars().all()
    for ident in idents:
        await db.delete(ident)
    links = (
        await db.execute(select(AlbumRolePack).where(AlbumRolePack.album_id == album.id))
    ).scalars().all()
    for link in links:
        await db.delete(link)
    await db.delete(album)
    await db.flush()


async def seed(*, force: bool = False, from_atu: bool = False) -> list[dict[str, Any]]:
    await _ensure_schema()
    catalog_path = FIXTURES / "catalog.json"
    if not catalog_path.exists():
        raise SystemExit(f"Missing {catalog_path}")

    results: list[dict[str, Any]] = []
    async with AsyncSessionLocal() as db:
        events = await _ensure_event_types_and_packs(db)
        owner = await _ensure_owner(db)
        pack_svc = RolePackService(SqlAlchemyRolePackRepository(db), events=None)

        for sample_meta in (json.loads(catalog_path.read_text()).get("samples") or []):
            key = sample_meta["key"]
            fixture_path = FIXTURES / f"{key}.json"
            if not fixture_path.exists():
                print(f"skip {key}: missing fixture")
                continue
            fixture = json.loads(fixture_path.read_text())
            title = fixture.get("title") or f"{SAMPLE_TITLE_PREFIX}{fixture.get('event_type')}"

            existing = (
                await db.execute(select(Album).where(Album.title == title))
            ).scalars().first()
            if existing and not force:
                print(f"exists album '{title}' id={existing.id} — skip (use --force)")
                results.append({"key": key, "album_id": existing.id, "title": title, "skipped": True})
                continue
            if existing and force:
                await _delete_sample_album(db, existing)
                await db.commit()

            slug = fixture.get("event_type_slug") or key
            et = events.get(slug)
            if not et:
                # try normalized
                alt = slug.replace("_", "-")
                et = events.get(alt) or events.get(slug.replace("-", "_"))
            if not et:
                raise SystemExit(f"Event type not found for slug={slug}")

            album = Album(
                title=title,
                event_type_id=et.id,
                orientation=fixture.get("agi_orientation") or "LANDSCAPE",
                bit_depth=16,
                sheet_count=int(fixture.get("sheet_count") or 1),
                album_size=fixture.get("album_size") or fixture.get("sheet_size") or "12x36",
                status="CONFIGURING",
                user_id=owner.id,
            )
            db.add(album)
            await db.flush()

            pack = await pack_svc.get_pack_for_event_slug(slug)
            if pack:
                db.add(
                    AlbumRolePack(album_id=album.id, role_pack_id=pack.id, is_primary=True)
                )
                await db.flush()

            if from_atu:
                try:
                    from app.services.atu_templates import get_template as atu_get_template

                    atu_id = fixture.get("atu_template_id") or fixture.get("id")
                    live = await asyncio.to_thread(atu_get_template, atu_id)
                    # reshape to blueprint-like
                    fixture = {
                        **fixture,
                        "blueprint": {
                            "template_id": atu_id,
                            "event_type": live.get("event_type") or fixture.get("event_type"),
                            "orientation": live.get("orientation") or fixture.get("orientation"),
                            "sheet_size": live.get("sheet_size") or fixture.get("sheet_size"),
                            "style_type": live.get("style_type") or fixture.get("style_type"),
                            "canvas": {
                                "width": live.get("canvas_width") or 3600,
                                "height": live.get("canvas_height") or 1200,
                            },
                            "slots": live.get("slots") or [],
                        },
                    }
                    print(f"  pulled ATU template {atu_id}")
                except Exception as exc:
                    print(f"  ATU fetch failed ({exc}); using offline fixture")

            template = await _apply_template_offline(db, album, fixture)
            await _register_identities(db, album, fixture.get("identities") or [], pack)
            synced = await _sync_rules(db, album.id)
            album.status = "READY_FOR_AUTO_FILL"
            await db.commit()

            slot_count = sum(len(s.get("slots") or []) for s in [sample_meta])
            # recount from DB
            sheets = (
                await db.execute(select(Sheet).where(Sheet.album_id == album.id))
            ).scalars().all()
            n_slots = 0
            for sh in sheets:
                n_slots += len(
                    (await db.execute(select(Slot).where(Slot.sheet_id == sh.id))).scalars().all()
                )
            n_idents = len(
                (
                    await db.execute(
                        select(IdentityRegistration).where(
                            IdentityRegistration.album_id == album.id
                        )
                    )
                ).scalars().all()
            )
            print(
                f"seeded {key}: album_id={album.id} template_id={template.id} "
                f"slots={n_slots} identities={n_idents} rules_synced={synced} "
                f"pack={pack.slug if pack else None}"
            )
            results.append(
                {
                    "key": key,
                    "album_id": album.id,
                    "title": title,
                    "template_id": template.id,
                    "atu_template_id": fixture.get("atu_template_id") or fixture.get("id"),
                    "event_type_slug": slug,
                    "role_pack_slug": fixture.get("role_pack_slug"),
                    "slots": n_slots,
                    "identities": n_idents,
                    "status": album.status,
                }
            )

    out_path = FIXTURES / "last_seed_result.json"
    out_path.write_text(json.dumps({"albums": results}, indent=2))
    print(f"Wrote {out_path}")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed AGI sample albums")
    parser.add_argument("--force", action="store_true", help="Replace existing SAMPLE albums")
    parser.add_argument(
        "--from-atu",
        action="store_true",
        help="Pull blueprints from live ATU (after scripts.seed_sample_templates)",
    )
    args = parser.parse_args()
    asyncio.run(seed(force=args.force, from_atu=args.from_atu))


if __name__ == "__main__":
    main()
