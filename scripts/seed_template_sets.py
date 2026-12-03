"""Upload two demo template sets for one event.

The sets are built from the built-in library's own PSD writer, then ingested
by the same reader the admin API uses. Pass --event to use another locked event.

    python -m scripts.seed_template_sets
    python -m scripts.seed_template_sets --event reception --look candid --size 12x30

Requires ATU_BACKEND_PATH (or a sibling ATU-Backend checkout), a migrated
database, and an admin user. Set ADMIN_EMAIL and ADMIN_PASSWORD to create that
user when it does not exist. The first set is published. The second stays draft.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _write_psd(atu: Path, event: str, look: str, orientation: str, size: str, index: int, destination: Path) -> None:
    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "from app.template_library.psd_writer import write_spread_psd\n"
        "from app.template_library.spread_library import build_spread\n"
        "from pathlib import Path\n"
        "spread = build_spread(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], int(sys.argv[6]))\n"
        "write_spread_psd(spread, Path(sys.argv[7]))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code, str(atu), event, look, orientation, size, str(index), str(destination)],
        cwd=str(atu),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-2000:] or "could not write the sample PSD")


async def _seed(args) -> None:
    from app.core.security import get_password_hash
    from app.db.session import AsyncSessionLocal
    from app.models.models import User
    from app.repositories.template_set_repository import SqlAlchemyTemplateSetRepository
    from app.repositories.user_repository import SqlAlchemyUserRepository
    from app.services.psd_ingest import atu_backend_path
    from app.services.template_set_service import TemplateSetService
    from sqlalchemy import select

    atu = atu_backend_path()
    if atu is None:
        raise SystemExit("Set ATU_BACKEND_PATH to the template service checkout.")
    work = ROOT / "fixtures" / "template_sets"
    work.mkdir(parents=True, exist_ok=True)
    packs = []
    for name, indexes in (("Demo set A", (1, 2)), ("Demo set B", (3, 4))):
        payloads = []
        for index in indexes:
            path = work / f"{args.event}-{args.look}-{args.orientation}-{args.size}-{name.split()[-1]}-{index}.psd"
            _write_psd(atu, args.event, args.look, args.orientation, args.size, index, path)
            payloads.append((path.name, path.read_bytes()))
        packs.append((name, payloads))

    async with AsyncSessionLocal() as session:
        users = SqlAlchemyUserRepository(session)
        email = os.environ.get("ADMIN_EMAIL", "admin@example.com")
        existing = await users.get_by_email(email)
        if existing is None:
            session.add(
                User(
                    email=email,
                    hashed_password=get_password_hash(os.environ.get("ADMIN_PASSWORD", "admin-change-me")),
                    role="ADMIN",
                    full_name="Template admin",
                    is_active=True,
                )
            )
            await session.commit()
            existing = await users.get_by_email(email)
        service = TemplateSetService(SqlAlchemyTemplateSetRepository(session))
        created = []
        for name, payloads in packs:
            result = await service.create(
                name=name,
                event=args.event,
                look=args.look,
                orientation=args.orientation,
                size=args.size,
                payloads=payloads,
                user_id=existing.id,
            )
            created.append(result)
            print(f"{name}: id={result.id} accepted={result.accepted} rejected={result.rejected}")
            for item in result.files:
                print(f"  {item.filename} {item.status} {item.problems}")
        await service.set_status(created[0].id, "published")
        print(f"published set {created[0].id}; draft set {created[1].id}")
        check = await session.execute(select(User).where(User.id == existing.id))
        if check.scalar_one().role != "ADMIN":
            raise SystemExit("seed user is not ADMIN")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", default="wedding")
    parser.add_argument("--look", default="traditional")
    parser.add_argument("--orientation", default="landscape")
    parser.add_argument("--size", default="15x28")
    args = parser.parse_args()
    asyncio.run(_seed(args))


if __name__ == "__main__":
    main()
