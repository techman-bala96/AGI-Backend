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


def test_letterbox_lower_third_safe_zone_geometry():
    """Chapter lower-third pill must sit strictly above the 2.35:1 bottom black bar with breathing room."""
    from app.services.video_renderer import letterbox_bar_height, lower_third_geometry

    for width, height in ((1280, 720), (1920, 1080)):
        bar = letterbox_bar_height(width, height, 2.35)
        assert bar > 0 and bar % 2 == 0
        geom = lower_third_geometry(width, height, letterbox_bar=bar)
        # Bottom edge of pill (y1) must be strictly above bottom bar top edge (height - bar) by >= 4% of height
        gap = geom["bar_top_y"] - geom["y1"]
        assert geom["y1"] < geom["bar_top_y"], f"Pill overlapped bottom bar at {width}x{height}: {geom}"
        assert gap >= int(height * 0.04), f"Insufficient clearance ({gap}px) above bottom bar at {width}x{height}"
        assert geom["y0"] > bar, "Pill must stay below top letterbox bar"

        # Standard non-letterboxed mode keeps pill comfortably above frame bottom
        plain = lower_third_geometry(width, height, letterbox_bar=0)
        assert plain["y1"] < height
        assert plain["y1"] > geom["y1"]


def test_outro_card_preserved_on_trimmed_1080p_letterbox_render(tmp_path: Path):
    """Trimmed + slowed 1080p letterbox render must preserve the full Album Intelligence outro card at the tail."""
    from app.services.video_renderer import _probe_duration, render_studio_film

    c1 = _make_sample_mp4(tmp_path / "shot1.mp4", duration=3.0, freq=330)
    c2 = _make_sample_mp4(tmp_path / "shot2.mp4", duration=3.0, freq=440)
    work_dir = tmp_path / "work"
    out_mp4 = tmp_path / "out_1080p_lb.mp4"

    project = {
        "title": "Ananya & Karthik",
        "event_type": "wedding",
        "event_date": "18 Dec 2026",
        "venue": "Chennai",
        "theme_id": "royal_classic",
        "film_mode": "highlight",
        "aspect_ratio": "16:9",
        "director": {
            "letterbox": True,
            "grade_intensity": "rich_film",
            "music_volume": 65,
            "original_audio_volume": 35,
            "export_quality": "1080p",
        },
    }
    shots = [
        {
            "shot_id": "s1",
            "source_path": str(c1),
            "start_s": 0.4,
            "end_s": 2.2,
            "duration_s": 1.8,
            "fps": 30.0,
            "has_audio": True,
            "chapter_id": "muhurtham",
            "chapter_label": "MUHURTHAM",
            "speed": 0.5,
            "slow_mo": True,
            "transition": "warm_light_leak",
            "included": True,
        },
        {
            "shot_id": "s2",
            "source_path": str(c2),
            "start_s": 0.3,
            "end_s": 2.1,
            "duration_s": 1.8,
            "fps": 30.0,
            "has_audio": True,
            "chapter_id": "reception",
            "chapter_label": "RECEPTION",
            "speed": 1.0,
            "slow_mo": False,
            "transition": "dissolve",
            "included": True,
        },
    ]

    result = render_studio_film(project, shots, music_path=None, work_dir=work_dir, out_mp4=out_mp4)
    assert out_mp4.exists()
    assert result["width"] == 1920 and result["height"] == 1080
    actual_dur = _probe_duration(out_mp4)
    # Intro (2.8s) + shot1 (1.8s @ 0.5x = 3.6s) + shot2 (1.8s) + outro (2.8s) minus ~1.4s transitions ~= 9.6s
    # If outro (~2.8s) were clipped, duration would be < 7.5s.
    assert actual_dur >= 8.5, f"Outro card appears clipped; actual_dur={actual_dur:.2f}s"

    # Extract a frame 1.0s before the end and confirm it matches the dark editorial outro background (not bright testsrc2)
    tail_png = tmp_path / "tail.png"
    probe_ts = max(0.5, actual_dur - 1.0)
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{probe_ts:.2f}", "-i", str(out_mp4), "-frames:v", "1", str(tail_png)],
        check=True,
        capture_output=True,
    )
    from PIL import Image
    im = Image.open(tail_png).convert("RGB")
    # Sample center band inside the 2.35:1 window — outro card has deep editorial background, low average luma (< 75)
    crop = im.crop((200, 220, 1720, 860))
    pixels = list(crop.getdata())
    avg_luma = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels[::37]) / max(1, len(pixels[::37]))
    assert avg_luma < 75.0, f"Expected dark editorial outro card at tail ({probe_ts:.2f}s), got avg_luma={avg_luma:.1f}"


def test_render_queue_concurrency_guard_and_positions():
    """Render queue must cap active jobs and report accurate FIFO queue_position."""
    import threading
    from app.services.video_render_queue import VideoRenderQueue

    q = VideoRenderQueue(max_concurrent=1)
    started_1 = threading.Event()
    release_1 = threading.Event()
    finished_2 = threading.Event()
    observed_positions: list[int] = []
    active_peaks: list[int] = []

    def job1() -> None:
        started_1.set()
        active_peaks.append(q.snapshot()["active_renders"])
        release_1.wait(timeout=5.0)

    def job2() -> None:
        active_peaks.append(q.snapshot()["active_renders"])
        finished_2.set()

    q1 = q.enqueue("proj_a", job1)
    assert q1["queue_position"] == 0
    assert started_1.wait(timeout=3.0)

    q2 = q.enqueue("proj_b", job2, on_queued=lambda pos: observed_positions.append(pos))
    assert q2["queue_position"] == 1
    assert q.status_for("proj_b")["queue_position"] == 1
    assert observed_positions == [1]

    release_1.set()
    assert finished_2.wait(timeout=3.0)
    time.sleep(0.05)
    assert q.status_for("proj_b")["queue_position"] == 0
    assert max(active_peaks) == 1


def test_video_studio_storage_summary_and_safe_cleanup(tmp_path: Path):
    """Storage endpoint reports disk usage and cleanup removes idle work intermediates without deleting rendered films."""
    from app.services.video_studio_store import project_dir

    client = TestClient(app)
    pid = client.post("/api/v1/video-studio/projects", json={"title": "Storage Test", "event_type": "wedding"}).json()["id"]
    try:
        pdir = project_dir(pid)
        # Seed a dummy temp chunk in work/ and a rendered film in output/
        temp_chunk = pdir / "work" / "stale_chunk.tmp"
        temp_chunk.write_bytes(b"x" * 65536)
        rendered_film = pdir / "output" / f"album_intelligence_{pid}.mp4"
        rendered_film.write_bytes(b"m" * 16384)

        summary = client.get("/api/v1/video-studio/storage")
        assert summary.status_code == 200
        sdata = summary.json()
        assert sdata["work_bytes"] >= 65536
        assert sdata["output_bytes"] >= 16384
        assert "queue" in sdata and sdata["queue"]["max_concurrent_renders"] >= 1

        cleaned = client.post("/api/v1/video-studio/storage/cleanup", json={"max_age_hours": 24.0, "include_raw_cache": False})
        assert cleaned.status_code == 200
        cdata = cleaned.json()
        assert cdata["freed_bytes"] >= 65536
        assert not temp_chunk.exists()
        assert rendered_film.exists(), "Cleanup must never delete rendered output films"
    finally:
        delete_project(pid)


def test_letterbox_safe_zone_uses_single_bar_helper_and_strict_clearance():
    """Pill bottom must sit strictly above height - bar_h - max(36, 4% height), with bar_h from letterbox_bar_height."""
    from app.services.video_renderer import (
        letterbox_bar_height,
        letterbox_filter,
        letterbox_safe_margin,
        lower_third_geometry,
    )

    for width, height in ((1280, 720), (1920, 1080), (720, 1280), (1080, 1920)):
        bar = letterbox_bar_height(width, height)
        assert f"h={bar}" in letterbox_filter(bar)
        assert f"y=ih-{bar}" in letterbox_filter(bar)
        geom = lower_third_geometry(width, height, letterbox_bar=bar)
        limit = height - bar - letterbox_safe_margin(height)
        assert geom["y1"] < limit, f"pill bottom {geom['y1']} not strictly above {limit} at {width}x{height}"
        assert geom["y0"] >= bar + letterbox_safe_margin(height)
        # A stale/mismatched bar argument can never move the pill: geometry re-derives bar_h from the helper
        assert lower_third_geometry(width, height, letterbox_bar=bar + 20) == geom


def test_outro_card_content_stays_inside_letterbox_safe_window(tmp_path: Path):
    """Border, crest, text and 'Crafted with Album Intelligence' footer stay inside [bar+36, h-bar-36] even after zoom."""
    from app.services.video_renderer import (
        CARD_ZOOM_MAX,
        _create_editorial_card_png,
        letterbox_bar_height,
        letterbox_safe_margin,
        letterbox_safe_window,
    )
    from app.services.video_themes import get_theme
    from PIL import Image
    import numpy as np

    theme = get_theme("royal_classic")
    for width, height in ((1280, 720), (1920, 1080)):
        bar = letterbox_bar_height(width, height)
        png = _create_editorial_card_png(
            tmp_path / f"outro_{height}.png", width, height, theme,
            kicker="Priya & Karthik", title="Forever Begins Today",
            subtitle="18 December 2026  ·  Thanjavur Palace Hall",
            footer="Crafted with Album Intelligence", letterbox_bar=bar,
        )
        a = np.asarray(Image.open(png).convert("RGB")).astype(int)
        # Background reference: the plain card interior just inside the left edge (glow only)
        b = np.empty_like(a)
        side = a[:, int(width * 0.10) : int(width * 0.10) + 36]
        b_side = np.median(side[int(height * 0.40) : int(height * 0.60)].reshape(-1, 3), axis=0)
        b[:, width // 2 - 250 : width // 2 + 250] = np.median(
            a[:, width // 2 - 250 : width // 2 + 250][int(height * 0.66) : int(height * 0.70)], axis=(0, 1)
        )
        # Only compare the outer columns where the border is the sole drawn element on plain card
        safe_top, safe_bot = letterbox_safe_window(width, height, bar)
        assert safe_top == bar + letterbox_safe_margin(height)
        # Map rows through the maximum Ken Burns zoom (content moves away from centre)
        cy = height / 2.0
        rows = np.where((np.abs(side - b_side).sum(axis=2) > 30).any(axis=1))[0]
        assert rows.size, "border not found"
        top_z = cy + (rows.min() - cy) * CARD_ZOOM_MAX
        bot_z = cy + (rows.max() - cy) * CARD_ZOOM_MAX
        assert top_z > safe_top, f"card border top {top_z:.1f} outside safe window {safe_top}"
        assert bot_z < safe_bot, f"card border bottom {bot_z:.1f} outside safe window {safe_bot}"
        # Footer glyphs: centre band below the subtitle
        band = np.abs(a[:, width // 2 - 250 : width // 2 + 250] - b[:, width // 2 - 250 : width // 2 + 250]).sum(axis=2)
        frows = np.where((band > 40).any(axis=1))[0]
        # Exclude the horizontal border lines; keep only footer glyphs between subtitle and border
        frows = frows[(frows > height * 0.62) & (frows < rows.max() - 6)]
        assert frows.size, "footer not found"
        foot_bot_z = cy + (frows.max() - cy) * CARD_ZOOM_MAX
        assert foot_bot_z < safe_bot, f"footer bottom {foot_bot_z:.1f} outside safe window {safe_bot}"
        assert foot_bot_z < bot_z, "footer must sit above the card border"


def test_renamed_chapter_on_same_chapter_id_shows_its_own_lower_third(tmp_path: Path):
    """Director renames clip 2 to RECEPTION while chapter_id stays 'ceremony': 02 · RECEPTION must still render."""
    from app.services.video_analyzer import number_chapters_in_playback_order
    from app.services.video_renderer import chapter_key, render_studio_film

    c1 = _make_sample_mp4(tmp_path / "a.mp4", duration=3.0, freq=330)
    c2 = _make_sample_mp4(tmp_path / "b.mp4", duration=3.0, freq=440)
    shots = [
        {"shot_id": "s1", "source_path": str(c1), "start_s": 0.3, "end_s": 2.1, "duration_s": 1.8, "fps": 30.0,
         "has_audio": True, "chapter_id": "ceremony", "chapter_label": "MUHURTHAM", "speed": 0.5, "included": True},
        {"shot_id": "s2", "source_path": str(c2), "start_s": 0.3, "end_s": 2.1, "duration_s": 1.8, "fps": 30.0,
         "has_audio": True, "chapter_id": "ceremony", "chapter_label": "RECEPTION", "speed": 0.5, "included": True},
    ]
    assert chapter_key(shots[0]) != chapter_key(shots[1])
    number_chapters_in_playback_order(shots)
    assert [s["chapter_number"] for s in shots] == ["01", "02"]

    project = {"title": "Priya & Karthik", "event_type": "wedding", "theme_id": "royal_classic",
               "film_mode": "highlight", "aspect_ratio": "16:9",
               "director": {"letterbox": True, "grade_intensity": "rich_film", "export_quality": "1080p"}}
    work = tmp_path / "work"
    out = tmp_path / "renamed.mp4"
    render_studio_film(project, shots, None, work, out)
    assert (work / "lt_000.png").exists(), "01 · MUHURTHAM lower-third missing"
    assert (work / "lt_001.png").exists(), "02 · RECEPTION lower-third missing"
