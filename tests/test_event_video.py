"""The event film is cut from real moving footage, drops bad stretches, and opens and closes with designed cards."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.services.ai.yunet_faces import detect_faces
from app.services.event_video import loudness, render_event_films
from app.services.film import titles
from app.services.film.music import BEAT, RATE, synthesize_bed

FOOTAGE = Path(__file__).resolve().parent / "fixtures" / "footage"
FAMILY = FOOTAGE / "family-candles-640.mp4"
CAKE = FOOTAGE / "cake-cutting-640.mp4"


def _run(command: list[str]) -> None:
    done = subprocess.run(command, capture_output=True)
    if done.returncode != 0:
        raise AssertionError(done.stderr.decode()[-1500:])


def _bad_clips(folder: Path) -> dict[str, Path]:
    """Real footage made dark, blurred and shaken, the way a careless phone clip would be."""
    folder.mkdir(parents=True, exist_ok=True)
    made = {
        "dark": "eq=brightness=-0.75:contrast=0.5",
        "blurred": "boxblur=22:3",
        "shaky": "crop=540:304:x='50+48*sin(t*31)':y='28+26*cos(t*27)',scale=640:360",
    }
    clips = {}
    for name, graph in made.items():
        target = folder / f"{name}.mp4"
        _run(["ffmpeg", "-y", "-t", "4", "-i", str(FAMILY), "-vf", graph, "-c:a", "copy", "-pix_fmt", "yuv420p", str(target)])
        clips[name] = target
    return clips


def _frame(path: Path, at: float) -> np.ndarray:
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True, check=True,
    )
    return cv2.imdecode(np.frombuffer(done.stdout, np.uint8), cv2.IMREAD_COLOR)


def test_yunet_finds_the_family_in_real_footage():
    faces = detect_faces(_frame(FAMILY, 2.0))
    assert len(faces) >= 2, faces


def test_film_drops_bad_footage_and_keeps_real_moments(tmp_path: Path):
    bad = _bad_clips(tmp_path / "bad")
    notes: list[tuple[float, str]] = []
    report = render_event_films(
        [bad["dark"], FAMILY, bad["blurred"], bad["shaky"], CAKE],
        tmp_path / "films",
        event="birthday",
        honoree="Asha",
        people="Asha and her family",
        venue="The Garden House",
        date="12 March 2026",
        chapters=["", "Family at the table", "", "", "Cutting the cake"],
        aspects=("16:9",),
        target_seconds=12,
        progress=lambda fraction, message: notes.append((fraction, message)),
    )
    film = report["films"]["16:9"]
    path = Path(film["path"])
    print(json.dumps(report, indent=1))

    assert {"dark", "blurry", "shaky"} <= set(report["removed_reasons"])
    kept_from = {item["clip"] for item in report["kept"]}
    assert kept_from <= {FAMILY.name, CAKE.name}, kept_from
    assert FAMILY.name in kept_from
    assert report["title"] == "Asha’s Birthday"

    detect = subprocess.run(
        ["ffmpeg", "-i", str(path), "-vf", "blackdetect=d=0.2:pic_th=0.10", "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    assert not [line for line in detect.stderr.splitlines() if "black_start" in line]

    assert abs(loudness(path) + 16) <= 1.5
    assert film["title"]["title_cap_fraction"][0] >= 0.07
    assert film["end"]["thank_you_cap_fraction"] >= 0.07
    assert notes and notes[-1][0] == 1.0

    probe = json.loads(
        subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True).stdout
    )
    tags = probe["format"].get("tags", {})
    assert tags.get("comment") == "Album Generation Intelligence"
    assert "title" not in tags and "encoder" not in tags
    sizes = {(s["width"], s["height"]) for s in probe["streams"] if s["codec_type"] == "video"}
    assert sizes == {(1920, 1080)}

    # The kept footage really moves (it is not a still held on screen).
    first = report["kept"][0]["film_start"]
    a = cv2.cvtColor(_frame(path, first + 0.6), cv2.COLOR_BGR2GRAY).astype(float)
    b = cv2.cvtColor(_frame(path, first + 1.6), cv2.COLOR_BGR2GRAY).astype(float)
    assert np.abs(a - b).mean() > 2.0

    # Every cut sits on the beat of the music bed.
    for item in report["kept"]:
        assert abs(item["film_start"] / BEAT - round(item["film_start"] / BEAT)) < 1e-6


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])
def test_title_and_end_cards_have_real_hierarchy(size):
    lead, word = titles.event_line("birthday", "Asha")
    assert (lead, word) == ("Asha’s", "Birthday")
    layers, metrics = titles.title_layers(
        size, kicker=titles.KICKERS["birthday"], lead=lead, word=word, names="Asha and her family",
        details="The Garden House  ·  12 March 2026",
    )
    assert min(metrics["title_cap_fraction"]) >= 0.07
    heights = [layer.image.shape[0] for layer in layers]
    title_height = max(heights)
    assert title_height >= 3 * heights[0]  # the event line dominates the small tracked kicker
    for layer in layers:
        assert layer.x >= size[0] * 0.08 and layer.x + layer.image.shape[1] <= size[0] * 0.92 + 40
    _end, end_metrics = titles.end_layers(size, names="Asha and her family", details="12 March 2026")
    assert end_metrics["thank_you_cap_fraction"] >= 0.07


def test_event_line_is_never_the_bare_event_word():
    for event in titles.EVENT_WORDS:
        lead, word = titles.event_line(event)
        assert lead, event


def test_still_photographs_are_refused(tmp_path: Path):
    still = tmp_path / "still.jpg"
    cv2.imwrite(str(still), _frame(FAMILY, 1.0))
    with pytest.raises(ValueError):
        render_event_films([still], tmp_path / "out", event="birthday", honoree="Asha", aspects=("16:9",))
    looped = tmp_path / "looped.mp4"
    _run(["ffmpeg", "-y", "-loop", "1", "-t", "5", "-i", str(still), "-pix_fmt", "yuv420p", str(looped)])
    with pytest.raises(ValueError):
        render_event_films([looped], tmp_path / "out", event="birthday", honoree="Asha", aspects=("16:9",))


def test_music_bed_has_a_steady_beat():
    audio = synthesize_bed(12.0, intro_beats=2)
    assert audio.shape[1] == 2 and abs(audio.shape[0] - 12 * RATE) <= 1
    assert 0.5 < float(np.max(np.abs(audio))) <= 0.81
    mono = audio.mean(axis=1)
    window = int(0.05 * RATE)
    on = [np.abs(mono[int(k * BEAT * RATE) : int(k * BEAT * RATE) + window]).mean() for k in range(4, 16, 2)]
    off = [np.abs(mono[int((k + 0.75) * BEAT * RATE) : int((k + 0.75) * BEAT * RATE) + window]).mean() for k in range(4, 16, 2)]
    assert np.mean(on) > np.mean(off)


def test_studio_render_button_uses_the_footage_cutter(tmp_path: Path, monkeypatch):
    from app.api.v1 import film_bridge

    monkeypatch.setattr(film_bridge, "ROOT", tmp_path / "film")
    monkeypatch.setattr(film_bridge.storage_service, "local_path", lambda key: Path(key))
    state = film_bridge._load(7)
    state["footage"] = [
        {"id": 1, "filename": FAMILY.name, "storage_path": str(FAMILY)},
        {"id": 2, "filename": CAKE.name, "storage_path": str(CAKE)},
    ]
    state["brief"] = {"event_name": "Asha’s Birthday", "main_persons": "Asha and her family", "venue": "The Garden House", "date": "12 March 2026"}
    state["jobs"] = [{"id": 1, "status": "QUEUED", "progress": 0, "output_url": None, "error_message": None}]
    film_bridge._save(7, state)
    film_bridge._render(7, 1)
    job = film_bridge._load(7)["jobs"][0]
    assert job["status"] == "COMPLETED", job
    assert (tmp_path / "film" / "7" / "1.mp4").is_file()
    assert (tmp_path / "film" / "7" / "1-9x16.mp4").is_file()
    assert job["kept"] and {item["clip"] for item in job["kept"]} <= {FAMILY.name, CAKE.name}
