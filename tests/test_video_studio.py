"""End-to-end unit & integration tests for Album Intelligence Video Studio."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.music_library import snap_duration_to_beats, studio_tracks
from app.services.video_ingest import DriveAccessError, parse_drive_url
from app.services.video_studio_store import delete_project
from app.services.video_themes import ASPECT_RATIOS, EVENT_PROFILES, FILM_MODES, VISUAL_THEMES


def _make_sample_mp4(path: Path, color: str = "0x8b5a2b", duration: float = 2.8, freq: int = 440) -> Path:
    """Create a genuine moving test video clip (animated testsrc2 + sine audio) via FFmpeg."""
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=640x360:rate=30:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq}:duration={duration}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True)
    assert proc.returncode == 0, proc.stderr.decode()[-800:]
    return path


def test_themes_events_modes_and_music_meta():
    assert {"wedding", "reception", "engagement", "birthday", "baby_shower", "family", "corporate", "custom"} <= set(EVENT_PROFILES)
    assert {"royal_classic", "modern_editorial", "warm_cinematic", "vibrant_celebration"} <= set(VISUAL_THEMES)
    assert {"teaser", "highlight", "full_film"} <= set(FILM_MODES)
    assert {"16:9", "9:16", "1:1"} <= set(ASPECT_RATIOS)

    tracks = studio_tracks("wedding")
    assert len(tracks) >= 4
    for t in tracks:
        assert Path(t["file"]).exists()
        assert t["bpm"] >= 60

    snapped = snap_duration_to_beats(3.1, bpm=90, min_s=2.0, max_s=6.0)
    assert 2.0 <= snapped <= 6.0


def test_google_drive_url_parser_and_errors():
    assert parse_drive_url("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWx/view?usp=sharing") == {
        "kind": "file",
        "id": "1AbCdEfGhIjKlMnOpQrStUvWx",
    }
    assert parse_drive_url("https://drive.google.com/drive/folders/1ZyXwVuTsRqPoNmLkJiHgFeDc?usp=drive_link") == {
        "kind": "folder",
        "id": "1ZyXwVuTsRqPoNmLkJiHgFeDc",
    }
    assert parse_drive_url("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUvWx")["kind"] == "file"

    with pytest.raises(DriveAccessError):
        parse_drive_url("https://example.com/not-drive")
    with pytest.raises(DriveAccessError):
        parse_drive_url("https://drive.google.com/drive/my-drive")


def test_video_studio_full_api_flow(tmp_path: Path):
    client = TestClient(app)

    # 1. Meta & music stream
    meta = client.get("/api/v1/video-studio/meta")
    assert meta.status_code == 200
    body = meta.json()
    assert body["product"] == "Album Intelligence"
    assert len(body["event_types"]) >= 8
    assert len(body["themes"]) == 4

    track_id = body["music_tracks"][0]["id"]
    m_resp = client.get(f"/api/v1/video-studio/music/{track_id}/stream", headers={"Range": "bytes=0-1023"})
    assert m_resp.status_code == 206
    assert m_resp.headers.get("cross-origin-resource-policy") == "cross-origin"

    # 2. Create project
    c_resp = client.post(
        "/api/v1/video-studio/projects",
        json={
            "title": "Priya & Arun",
            "event_type": "wedding",
            "event_date": "18 December 2026",
            "venue": "Thanjavur Palace Hall",
            "theme_id": "royal_classic",
            "film_mode": "highlight",
            "aspect_ratio": "16:9",
            "music_id": track_id,
        },
    )
    assert c_resp.status_code == 200
    proj = c_resp.json()
    pid = proj["id"]

    try:
        # 3. Reject still image cleanly
        fake_jpg = tmp_path / "photo.jpg"
        fake_jpg.write_bytes(b"\xff\xd8\xff\xe0still-photo")
        rej = client.post(
            f"/api/v1/video-studio/projects/{pid}/upload",
            files=[("files", ("photo.jpg", fake_jpg.read_bytes(), "image/jpeg"))],
        )
        assert rej.status_code == 400
        assert "Still photos" in rej.json()["detail"]

        # 4. Reject invalid Drive link cleanly
        bad_drive = client.post(
            f"/api/v1/video-studio/projects/{pid}/import-drive",
            json={"url": "https://notgoogle.com/abc"},
        )
        assert bad_drive.status_code == 400

        # 5. Upload 2 genuine moving raw video clips
        c1 = _make_sample_mp4(tmp_path / "venue.mp4", duration=2.8, freq=330)
        c2 = _make_sample_mp4(tmp_path / "ceremony.mp4", duration=2.8, freq=440)
        up = client.post(
            f"/api/v1/video-studio/projects/{pid}/upload",
            files=[
                ("files", ("venue.mp4", c1.read_bytes(), "video/mp4")),
                ("files", ("ceremony.mp4", c2.read_bytes(), "video/mp4")),
            ],
        )
        assert up.status_code == 200
        up_data = up.json()
        assert up_data["added_count"] == 2
        assert len(up_data["project"]["clips"]) == 2

        clip0 = up_data["project"]["clips"][0]
        th = client.get(clip0["thumb_url"])
        assert th.status_code == 200
        assert th.headers["content-type"].startswith("image/jpeg")

        # 6. Generate film & poll until ready
        gen = client.post(f"/api/v1/video-studio/projects/{pid}/generate")
        assert gen.status_code == 200

        deadline = time.monotonic() + 60.0
        final = None
        while time.monotonic() < deadline:
            r = client.get(f"/api/v1/video-studio/projects/{pid}")
            assert r.status_code == 200
            final = r.json()
            if final["status"] in {"ready", "error"}:
                break
            time.sleep(0.25)

        assert final is not None
        assert final["status"] == "ready", f"Generation failed: {final.get('error')}"
        assert final["output"] is not None
        assert final["output"]["duration_s"] > 5.0
        assert final["output"]["size_bytes"] > 20000
        assert len(final["timeline"]["shots"]) >= 2

        # 7. Range streaming preview & download
        prev = client.get(f"/api/v1/video-studio/projects/{pid}/preview", headers={"Range": "bytes=0-4095"})
        assert prev.status_code == 206
        assert prev.headers["content-type"].startswith("video/mp4")

        dl = client.get(f"/api/v1/video-studio/projects/{pid}/download")
        assert dl.status_code == 200
        assert "attachment" in dl.headers.get("content-disposition", "")

        # 8. Timeline edit (toggle slow-mo + theme change) without error
        shot0 = final["timeline"]["shots"][0]
        patch = client.patch(
            f"/api/v1/video-studio/projects/{pid}/timeline",
            json={
                "theme_id": "warm_cinematic",
                "shots": [{"shot_id": shot0["shot_id"], "slow_mo": not shot0["slow_mo"]}],
                "rerender": False,
            },
        )
        assert patch.status_code == 200
        assert patch.json()["theme_id"] == "warm_cinematic"

        # 9. Clean raw cache while keeping final rendered output intact
        clean = client.delete(f"/api/v1/video-studio/projects/{pid}/raw-cache")
        assert clean.status_code == 200
        assert clean.json()["raw_cleaned"] is True
        assert client.get(f"/api/v1/video-studio/projects/{pid}/preview", headers={"Range": "bytes=0-1023"}).status_code == 206
    finally:
        delete_project(pid)


def test_chapter_lower_thirds_numbered_sequentially_in_playback_order():
    """Lower-thirds must read 01, 02, 03... in playback order, even when the first chapter is THE CEREMONY."""
    from app.services.video_analyzer import number_chapters_in_playback_order

    # Mirrors the reviewed 4-clip wedding test: ceremony first, then celebration.
    shots = [
        {"shot_id": "shot-01", "chapter_id": "ceremony", "chapter_label": "THE CEREMONY", "chapter_number": "03", "included": True},
        {"shot_id": "shot-02", "chapter_id": "celebration", "chapter_label": "CELEBRATION", "chapter_number": "04", "included": True},
        {"shot_id": "shot-03", "chapter_id": "celebration", "chapter_label": "CELEBRATION", "chapter_number": "04", "included": True},
        {"shot_id": "shot-04", "chapter_id": "celebration", "chapter_label": "CELEBRATION", "chapter_number": "04", "included": True},
    ]
    number_chapters_in_playback_order(shots)
    assert [s["chapter_number"] for s in shots] == ["01", "01", "01", "01"] or [s["chapter_number"] for s in shots] == ["01", "02", "02", "02"]
    assert shots[0]["chapter_number"] == "01"
    assert shots[1]["chapter_number"] == "02"

    full = [
        {"chapter_id": "venue", "chapter_number": "01", "included": True},
        {"chapter_id": "portraits", "chapter_number": "02", "included": True},
        {"chapter_id": "ceremony", "chapter_number": "03", "included": True},
        {"chapter_id": "ceremony", "chapter_number": "03", "included": False},
        {"chapter_id": "celebration", "chapter_number": "04", "included": True},
    ]
    number_chapters_in_playback_order(full)
    assert [s["chapter_number"] for s in full if s["included"]] == ["01", "02", "03", "04"]


def test_analyzed_timeline_starts_chapters_at_01(tmp_path: Path):
    from app.services.video_analyzer import analyze_and_plan_timeline
    from app.services.video_ingest import probe_video

    clips = []
    for i, freq in enumerate((300, 420, 520)):
        p = _make_sample_mp4(tmp_path / f"clip{i}.mp4", duration=3.2, freq=freq)
        meta = probe_video(p)
        clips.append({"id": f"c{i}", "name": p.name, "path": str(p), "order": i, **meta})
    plan = analyze_and_plan_timeline(clips, "wedding", "highlight", bpm=84)
    numbers = [s["chapter_number"] for s in plan["shots"]]
    assert numbers, "expected shots"
    assert numbers[0] == "01"
    begins = [n for i, n in enumerate(numbers) if i == 0 or plan["shots"][i]["chapter_id"] != plan["shots"][i - 1]["chapter_id"]]
    assert begins == [f"{k:02d}" for k in range(1, len(begins) + 1)]


def test_director_controls_and_per_clip_pro_edits(tmp_path: Path):
    client = TestClient(app)
    pid = client.post("/api/v1/video-studio/projects", json={"title": "Director Test", "event_type": "wedding"}).json()["id"]
    try:
        c1 = _make_sample_mp4(tmp_path / "a.mp4", duration=3.2, freq=330)
        c2 = _make_sample_mp4(tmp_path / "b.mp4", duration=3.2, freq=440)
        up = client.post(
            f"/api/v1/video-studio/projects/{pid}/upload",
            files=[("files", ("a.mp4", c1.read_bytes(), "video/mp4")), ("files", ("b.mp4", c2.read_bytes(), "video/mp4"))],
        )
        assert up.status_code == 200
        client.post(f"/api/v1/video-studio/projects/{pid}/generate")
        deadline = time.monotonic() + 90
        final = None
        while time.monotonic() < deadline:
            final = client.get(f"/api/v1/video-studio/projects/{pid}").json()
            if final["status"] in {"ready", "error"}:
                break
            time.sleep(0.3)
        assert final["status"] == "ready", final.get("error")
        assert final["director"]["export_quality"] == "720p"
        shot = final["timeline"]["shots"][0]

        bad = client.patch(f"/api/v1/video-studio/projects/{pid}/timeline", json={"shots": [{"shot_id": shot["shot_id"], "speed": 0.9}]})
        assert bad.status_code == 422
        bad2 = client.patch(f"/api/v1/video-studio/projects/{pid}/timeline", json={"director": {"export_quality": "4k"}})
        assert bad2.status_code == 422
        bad3 = client.patch(f"/api/v1/video-studio/projects/{pid}/timeline", json={"director": {"music_volume": 140}})
        assert bad3.status_code == 422
        bad4 = client.patch(
            f"/api/v1/video-studio/projects/{pid}/timeline",
            json={"shots": [{"shot_id": shot["shot_id"], "end_s": 99}]},
        )
        assert bad4.status_code == 422

        patch = client.patch(
            f"/api/v1/video-studio/projects/{pid}/timeline",
            json={
                "shots": [
                    {
                        "shot_id": shot["shot_id"],
                        "chapter_label": "MUHURTHAM",
                        "start_s": 0.2,
                        "end_s": 2.4,
                        "speed": 0.5,
                        "transition": "warm_light_leak",
                    }
                ],
                "director": {
                    "letterbox": True,
                    "grade_intensity": "rich_film",
                    "music_volume": 70,
                    "original_audio_volume": 30,
                    "export_quality": "1080p",
                },
                "rerender": True,
            },
        )
        assert patch.status_code == 200, patch.text
        deadline = time.monotonic() + 150
        final = None
        while time.monotonic() < deadline:
            final = client.get(f"/api/v1/video-studio/projects/{pid}").json()
            if final["status"] in {"ready", "error"}:
                break
            time.sleep(0.3)
        assert final["status"] == "ready", final.get("error")
        edited = next(s for s in final["timeline"]["shots"] if s["shot_id"] == shot["shot_id"])
        assert edited["chapter_label"] == "MUHURTHAM"
        assert edited["start_s"] == 0.2 and edited["end_s"] == 2.4
        assert edited["speed"] == 0.5 and edited["slow_mo"] is True
        assert edited["transition"] == "warm_light_leak"
        assert final["director"]["letterbox"] is True
        assert final["director"]["grade_intensity"] == "rich_film"
        assert final["output"]["width"] == 1920 and final["output"]["height"] == 1080
    finally:
        delete_project(pid)
