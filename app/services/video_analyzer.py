"""Fast, low-RAM video analysis, junk filtering, face-priority scoring, and story-arc chapter planning."""
from __future__ import annotations

import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .face_detect import face_boxes
from .music_library import snap_duration_to_beats
from .video_themes import get_event_profile, get_film_mode


def _sample_frames_pipe(
    video_path: Path,
    duration_s: float,
    sample_fps: float = 1.5,
    width: int = 320,
) -> list[tuple[float, np.ndarray]]:
    """Stream downscaled RGB frames via ffmpeg pipe in O(1) memory per frame."""
    # Cap total sampled frames per clip so even a 20-minute raw clip analyzes in seconds
    max_samples = 90
    if duration_s > 0 and duration_s * sample_fps > max_samples:
        sample_fps = max(0.2, max_samples / duration_s)

    # Probe aspect ratio quickly to compute even height
    height = 180
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if probe.returncode == 0 and "x" in probe.stdout:
        try:
            sw, sh = [int(x) for x in probe.stdout.strip().splitlines()[0].split("x")[:2]]
            if sw > 0 and sh > 0:
                height = max(96, int(round(width * sh / sw / 2.0) * 2))
        except ValueError:
            pass

    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps={sample_fps:.3f},scale={width}:{height}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    frame_bytes = width * height * 3
    frames: list[tuple[float, np.ndarray]] = []
    idx = 0
    try:
        assert proc.stdout is not None
        while len(frames) < max_samples:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            img = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3)).copy()
            ts = round(idx / sample_fps, 2)
            frames.append((ts, img))
            idx += 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    return frames


def number_chapters_in_playback_order(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Number chapter lower-thirds 01, 02, 03... by the order chapters actually begin in playback.

    Profile chapter numbers (e.g. "03" for THE CEREMONY) describe the story template, not the
    film; the first chapter the viewer sees must always read "01". A chapter that begins again
    later in the film counts as a new beginning and gets the next number.
    """
    prev_key: str | None = None
    seq = 0
    for shot in shots:
        if not shot.get("included", True):
            continue
        key = str(shot.get("chapter_id") or shot.get("chapter_label") or "")
        if key != prev_key:
            seq += 1
            prev_key = key
        shot["chapter_number"] = f"{seq:02d}"
    return shots


def _score_single_clip(clip: dict[str, Any], mode_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Analyze one raw clip and return ranked candidate shot windows (rejecting junk)."""
    video_path = Path(clip["path"])
    duration_s = float(clip.get("duration_s") or 0.0)
    fps = float(clip.get("fps") or 30.0)
    if not video_path.exists() or duration_s < 0.5:
        return []

    sample_fps = 1.5 if duration_s <= 45.0 else 0.75
    frames = _sample_frames_pipe(video_path, duration_s, sample_fps=sample_fps, width=320)
    if not frames:
        return []

    rows: list[dict[str, Any]] = []
    prev_gray: np.ndarray | None = None
    prev_diff: float | None = None

    for ts, bgr in frames:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        brightness = float(gray.mean())

        motion = 0.0
        jitter = 0.0
        if prev_gray is not None:
            diff = float(np.mean(np.abs(gray.astype(np.float32) - prev_gray.astype(np.float32))))
            motion = diff
            if prev_diff is not None:
                jitter = abs(diff - prev_diff)
            prev_diff = diff
        prev_gray = gray

        # Fast YuNet face detection on the 320px BGR frame
        faces = face_boxes(bgr)
        face_count = len(faces)
        max_face_area = 0.0
        if faces:
            h, w = bgr.shape[:2]
            frame_area = float(max(1, h * w))
            max_face_area = max((fw * fh) / frame_area for (_fx, _fy, fw, fh) in faces)

        # Exposure score: sweet spot 55..205, penalize pocket/dark or blown-out
        if brightness < 24 or brightness > 242:
            exp_score = 0.0
        elif 55 <= brightness <= 205:
            exp_score = 1.0
        elif brightness < 55:
            exp_score = (brightness - 24) / 31.0
        else:
            exp_score = (242 - brightness) / 37.0

        # Sharpness score (normalized 0..1)
        sharp_score = min(1.0, sharpness / 140.0) if sharpness >= 18.0 else 0.0

        # Stability score: reward gentle smooth motion (2..18), penalize violent shake (>34 or high jitter)
        # Samples are ~0.67s apart, so ordinary movement or a cut inside the clip already
        # produces large frame differences; only sustained erratic change marks real shake.
        if jitter > 45.0:
            stab_score = 0.1
        elif motion < 0.8:
            stab_score = 0.45  # static/idle
        else:
            stab_score = max(0.35, 1.0 - max(0.0, motion - 18.0) / 28.0 - jitter / 26.0)

        face_bonus = 0.0
        if face_count > 0:
            face_bonus = min(0.45, 0.22 + 0.08 * min(face_count, 3) + min(0.15, max_face_area * 1.4))

        junk = exp_score == 0.0 or sharp_score == 0.0 or stab_score <= 0.15
        quality = 0.0 if junk else round(0.35 * sharp_score + 0.25 * exp_score + 0.25 * stab_score + face_bonus, 3)

        rows.append(
            {
                "t": ts,
                "sharpness": round(sharpness, 1),
                "brightness": round(brightness, 1),
                "motion": round(motion, 2),
                "jitter": round(jitter, 2),
                "face_count": face_count,
                "max_face_area": round(max_face_area, 4),
                "quality": quality,
                "junk": junk,
            }
        )

    # Build candidate windows from surviving frames
    min_w = float(mode_cfg["min_clip_s"])
    max_w = float(mode_cfg["max_clip_s"])
    win_len = min(duration_s, max(min_w, min(max_w, 4.0 if mode_cfg["id"] != "full_film" else 10.0)))

    # If the clip is short, evaluate as 1 whole window; if longer, slide windows with stride = win_len * 0.75
    starts: list[float] = []
    if duration_s <= win_len * 1.35:
        starts = [0.0]
        win_len = min(duration_s, max_w)
    else:
        stride = max(1.5, win_len * 0.75)
        cursor = 0.0
        while cursor + min_w * 0.75 <= duration_s:
            starts.append(round(cursor, 2))
            cursor += stride

    candidates: list[dict[str, Any]] = []
    for st in starts:
        en = round(min(duration_s, st + win_len), 2)
        seg_rows = [r for r in rows if st - 0.5 <= r["t"] <= en + 0.5] or rows
        good_rows = [r for r in seg_rows if not r["junk"]]
        if not good_rows and len(seg_rows) > 0:
            # Keep best fallback only if entire clip is low-light (never return completely empty if user uploaded 1 clip)
            avg_q = 0.12
            avg_faces = 0.0
            avg_motion = float(np.mean([r["motion"] for r in seg_rows]))
            max_face = 0.0
            is_junk = True
        else:
            avg_q = float(np.mean([r["quality"] for r in good_rows]))
            avg_faces = float(np.mean([r["face_count"] for r in good_rows]))
            avg_motion = float(np.mean([r["motion"] for r in good_rows]))
            max_face = float(max(r["max_face_area"] for r in good_rows))
            is_junk = len(good_rows) < len(seg_rows) * 0.35

        # Classify shot role logically from composition & motion
        if avg_faces >= 2.6:
            role = "celebration"
            shot_type = "group_celebration"
        elif avg_faces >= 1.5 and avg_motion >= 5.5:
            role = "ceremony"
            shot_type = "ritual_moment"
        elif avg_faces >= 0.8:
            role = "portrait" if max_face >= 0.035 else "ceremony"
            shot_type = "couple_or_portrait" if role == "portrait" else "ceremony_moment"
        else:
            role = "establishing"
            shot_type = "venue_establishing"

        candidates.append(
            {
                "clip_id": clip["id"],
                "clip_name": clip["name"],
                "source_path": str(video_path),
                "clip_order": int(clip.get("order", 0)),
                "creation_time": clip.get("creation_time", ""),
                "start_s": st,
                "end_s": en,
                "duration_s": round(en - st, 2),
                "fps": fps,
                "has_audio": bool(clip.get("has_audio", False)),
                "score": round(avg_q, 3),
                "face_count": round(avg_faces, 2),
                "motion": round(avg_motion, 2),
                "role": role,
                "shot_type": shot_type,
                "junk": is_junk,
                "slow_mo": False,
                "included": True,
            }
        )

    return candidates


def analyze_and_plan_timeline(
    clips: list[dict[str, Any]],
    event_type: str,
    film_mode: str,
    bpm: int | float = 90,
) -> dict[str, Any]:
    """Analyze all raw clips in parallel, drop junk, assign chapters, mark slow-mo, and snap to beats."""
    profile = get_event_profile(event_type)
    mode_cfg = get_film_mode(film_mode)

    all_candidates: list[dict[str, Any]] = []
    max_workers = min(4, max(1, len(clips)))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_score_single_clip, c, mode_cfg) for c in clips]
        for fut in futures:
            all_candidates.extend(fut.result())

    if not all_candidates:
        return {"shots": [], "dropped_count": 0, "chapters": profile["chapters"], "estimated_duration_s": 0.0}

    surviving = [c for c in all_candidates if not c["junk"]]
    dropped_count = len(all_candidates) - len(surviving)
    if not surviving:
        # Fallback: keep top candidates if every frame was borderline
        surviving = sorted(all_candidates, key=lambda x: x["score"], reverse=True)[: max(1, len(clips))]
        dropped_count = len(all_candidates) - len(surviving)

    # Select up to target budget & max_shots
    target_s = float(mode_cfg["target_seconds"])
    max_shots = int(mode_cfg["max_shots"])

    if mode_cfg["chronological"]:
        # Full film mode: keep chronological order across clips, dropping only junk
        selected = sorted(surviving, key=lambda x: (x["creation_time"] or "", x["clip_order"], x["start_s"]))
        selected = selected[:max_shots]
    else:
        # Highlight / Teaser: ensure every uploaded clip gets representation if good, then fill by highest quality
        by_clip: dict[str, list[dict[str, Any]]] = {}
        for cand in surviving:
            by_clip.setdefault(cand["clip_id"], []).append(cand)

        picked: list[dict[str, Any]] = []
        picked_keys: set[tuple[str, float]] = set()
        for cid, group in by_clip.items():
            best = max(group, key=lambda x: x["score"])
            picked.append(best)
            picked_keys.add((best["clip_id"], best["start_s"]))

        remaining = [c for c in surviving if (c["clip_id"], c["start_s"]) not in picked_keys]
        remaining.sort(key=lambda x: x["score"], reverse=True)

        total_dur = sum(x["duration_s"] for x in picked)
        for cand in remaining:
            if len(picked) >= max_shots or total_dur >= target_s:
                break
            # Avoid overlapping windows from the same clip
            overlaps = any(
                p["clip_id"] == cand["clip_id"] and not (cand["end_s"] <= p["start_s"] + 0.3 or cand["start_s"] >= p["end_s"] - 0.3)
                for p in picked
            )
            if overlaps:
                continue
            picked.append(cand)
            total_dur += cand["duration_s"]

        # Arrange into logical event story-arc order: establishing -> portrait -> ceremony -> celebration
        role_rank = {"establishing": 0, "portrait": 1, "ceremony": 2, "celebration": 3}
        selected = sorted(
            picked,
            key=lambda x: (role_rank.get(x["role"], 2), x["clip_order"], x["start_s"]),
        )

    # Assign story-arc chapter labels cleanly across selected shots
    chapters = profile["chapters"]
    role_to_chapter = {ch["role_hint"]: ch for ch in chapters}
    n_shots = len(selected)
    for idx, shot in enumerate(selected):
        if mode_cfg["chronological"]:
            ch_idx = min(len(chapters) - 1, int(math.floor(idx * len(chapters) / max(1, n_shots))))
            ch = chapters[ch_idx]
        else:
            ch = role_to_chapter.get(shot["role"]) or chapters[min(len(chapters) - 1, idx % len(chapters))]
        shot["chapter_id"] = ch["id"]
        shot["chapter_number"] = ch["number"]
        shot["chapter_label"] = ch["label"]
        shot["shot_id"] = f"shot-{idx + 1:02d}"

        # Snap shot duration to musical beat grid (keeping within available clip bounds)
        max_avail = max(1.0, shot["end_s"] - shot["start_s"])
        snapped = snap_duration_to_beats(
            max_avail,
            bpm=bpm,
            min_s=min(max_avail, float(mode_cfg["min_clip_s"])),
            max_s=min(max_avail, float(mode_cfg["max_clip_s"])),
        )
        shot["end_s"] = round(shot["start_s"] + min(max_avail, snapped), 2)
        shot["duration_s"] = round(shot["end_s"] - shot["start_s"], 2)

    number_chapters_in_playback_order(selected)

    # Automatically enable smooth slow-mo on top emotional hero shots (faces present or highest score)
    slow_mo_budget = min(int(mode_cfg["slow_mo_slots"]), max(1, len(selected) // 2))
    hero_candidates = sorted(
        selected,
        key=lambda x: (x["fps"] >= 48.0, x["face_count"] >= 0.8, x["score"]),
        reverse=True,
    )
    for hero in hero_candidates[:slow_mo_budget]:
        if hero["duration_s"] >= 1.8:
            hero["slow_mo"] = True

    est_dur = round(5.8 + sum(s["duration_s"] * (1.35 if s["slow_mo"] else 1.0) for s in selected), 1)
    return {
        "shots": selected,
        "dropped_count": dropped_count,
        "chapters": chapters,
        "estimated_duration_s": est_dur,
    }
