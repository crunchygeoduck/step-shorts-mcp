"""Automatic post-render QA: loudness, true peak, black/frozen picture, A/V length and duration checks."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

LOUDNESS_TOLERANCE_LU = 2.0
MAX_TRUE_PEAK_DBTP = -1.0
AV_TOLERANCE_SEC = 0.1
DURATION_TOLERANCE_SEC = 0.25
FREEZE_MIN_SEC = 3.0


def _stream_durations(path: Path) -> dict[str, float]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out: dict[str, float] = {}
    try:
        for s in json.loads(proc.stdout or "{}").get("streams", []):
            if s.get("duration") not in (None, "N/A"):
                out.setdefault(s["codec_type"], float(s["duration"]))
    except ValueError:
        pass
    return out


def check_clip(
    path: str | Path,
    expected_sec: float | None = None,
    has_audio: bool = True,
    normalized: bool = True,
    target_lufs: float = -14.0,
) -> dict[str, Any]:
    """Analyse a rendered clip in one FFmpeg pass.

    `issues` are likely problems worth fixing before upload; `notes` are things to glance at (a frozen
    picture is often a deliberate still shot in a tutorial).
    """
    p = Path(path)
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(p),
           "-vf", f"blackdetect=d=0.4:pix_th=0.10,freezedetect=n=0.003:d={FREEZE_MIN_SEC:g}"]
    if has_audio:
        cmd += ["-af", "ebur128=peak=true:framelog=quiet"]
    cmd += ["-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    err = proc.stderr
    durations = _stream_durations(p)
    video_sec = durations.get("video")
    audio_sec = durations.get("audio")

    black = [
        (float(a), float(b))
        for a, b in re.findall(r"black_start:\s*([0-9.]+)\s+black_end:\s*([0-9.]+)", err)
    ]
    frozen: list[tuple[float, float]] = []
    start: float | None = None
    for line in err.splitlines():
        m = re.search(r"freeze_start:\s*([0-9.]+)", line)
        if m:
            start = float(m.group(1))
            continue
        m = re.search(r"freeze_end:\s*([0-9.]+)", line)
        if m and start is not None:
            frozen.append((start, float(m.group(1))))
            start = None
    if start is not None:  # frozen until the end: FFmpeg prints no freeze_end
        frozen.append((start, video_sec or start))

    lufs = peak = None
    m = re.search(r"\bI:\s*(-?[0-9.]+|-inf)\s*LUFS", err)
    if m and m.group(1) != "-inf":
        lufs = float(m.group(1))
    m = re.search(r"True peak:\s*\n\s*Peak:\s*(-?[0-9.]+|-inf)", err)
    if m and m.group(1) != "-inf":
        peak = float(m.group(1))

    issues: list[str] = []
    notes: list[str] = []
    if proc.returncode != 0:
        issues.append(f"Clip could not be decoded cleanly: {err.strip().splitlines()[-1] if err.strip() else 'unknown error'}")
    if has_audio and normalized and lufs is not None and abs(lufs - target_lufs) > LOUDNESS_TOLERANCE_LU:
        issues.append(f"Loudness {lufs:.1f} LUFS (target {target_lufs:.0f})")
    if has_audio and peak is not None and peak > MAX_TRUE_PEAK_DBTP:
        issues.append(f"True peak {peak:.1f} dBTP — may distort after platform re-encoding")
    for a, b in black:
        issues.append(f"Black picture {a:.1f}–{b:.1f} s")
    for a, b in frozen:
        notes.append(f"Picture frozen {a:.1f}–{b:.1f} s ({b - a:.1f} s) — fine if it's a deliberate still shot")
    if video_sec is not None and audio_sec is not None and abs(video_sec - audio_sec) > AV_TOLERANCE_SEC:
        issues.append(f"Audio and video lengths differ by {abs(video_sec - audio_sec):.2f} s")
    if expected_sec is not None and video_sec is not None and abs(video_sec - expected_sec) > DURATION_TOLERANCE_SEC:
        issues.append(f"Duration {video_sec:.2f} s, expected {expected_sec:.2f} s")

    return {
        "ok": not issues,
        "issues": issues,
        "notes": notes,
        "integrated_lufs": lufs,
        "true_peak_dbtp": peak,
        "video_sec": round(video_sec, 3) if video_sec is not None else None,
        "audio_sec": round(audio_sec, 3) if audio_sec is not None else None,
        "black": [[round(a, 2), round(b, 2)] for a, b in black],
        "frozen": [[round(a, 2), round(b, 2)] for a, b in frozen],
    }


def duration_warnings(duration_sec: float, limits: dict[str, float]) -> list[str]:
    """Platforms whose length limit this clip exceeds (limits come from brand.json / RenderStyle)."""
    return [f"{name} ({limit:g} s)" for name, limit in sorted(limits.items(), key=lambda kv: kv[1]) if duration_sec > limit]
