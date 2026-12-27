"""Publishing helpers: upload kit (titles/descriptions/hashtags), YouTube chapters, and condensed edits."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .media import format_timestamp

YOUTUBE_MIN_CHAPTER_SEC = 10.0
YOUTUBE_TITLE_MAX = 100


def clip_label(step: dict[str, Any]) -> str:
    badge = "PRO TIP" if step.get("category") == "tip" else "STEP"
    return f"{badge} {step.get('step_number')}: {step.get('title')}"


def _hashtag(tag: str) -> str:
    tag = "".join(ch for ch in str(tag).strip().lstrip("#") if ch.isalnum() or ch == "_")
    return f"#{tag}" if tag else ""


def _chapter_stamp(sec: float) -> str:
    sec = int(max(0.0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def youtube_chapters(entries: list[tuple[float, str]], intro_title: str = "Intro") -> tuple[list[str], str | None]:
    """YouTube description chapters from (start_sec, title) pairs.

    YouTube's rules: the first chapter starts at 00:00, there are at least 3, and each lasts >= 10 s.
    Returns (lines, warning).
    """
    entries = sorted((max(0.0, float(t)), title) for t, title in entries)
    chapters: list[tuple[float, str]] = []
    if not entries or entries[0][0] >= YOUTUBE_MIN_CHAPTER_SEC:
        chapters.append((0.0, intro_title))
    for t, title in entries:
        if not chapters:
            chapters.append((0.0, title))
        elif t - chapters[-1][0] >= YOUTUBE_MIN_CHAPTER_SEC:
            chapters.append((t, title))
    warning = None
    if len(chapters) < 3:
        warning = "YouTube needs at least 3 chapters of 10 s or more — these won't show as chapters."
    return [f"{_chapter_stamp(t)} {title}" for t, title in chapters], warning


def write_upload_kit(
    out_dir: Path,
    steps: list[dict[str, Any]],
    clips: list[dict[str, Any]],
    default_hashtags: list[str] | None = None,
    source_duration: float | None = None,
    only_approved: bool = False,
    dest_dir: Path | None = None,
) -> dict[str, Any]:
    """Write upload_kit.csv/json (one row per clip) and youtube_chapters.txt for the long-form source video.

    `steps` and `clips` must be aligned (same order). Titles are trimmed to YouTube's 100-character limit;
    `description`/`hashtags` come from each step (Claude fills them in) plus the brand's default hashtags.
    """
    dest = dest_dir or out_dir
    rows: list[dict[str, Any]] = []
    for step, clip in zip(steps, clips):
        if only_approved and step.get("status") != "approved":
            continue
        if not clip or clip.get("error") or not clip.get("short_path"):
            continue
        tags = [t for t in (_hashtag(h) for h in [*(step.get("hashtags") or []), *(default_hashtags or [])]) if t]
        tags = list(dict.fromkeys(tags))
        title = str(step.get("title") or "")[:YOUTUBE_TITLE_MAX]
        rows.append(
            {
                "file": Path(clip["short_path"]).name,
                "web_16x9_file": Path(clip["landscape_path"]).name if clip.get("landscape_path") else "",
                "title": title,
                "description": (step.get("description") or "").strip(),
                "hashtags": " ".join(tags),
                "duration_sec": clip.get("output_duration_sec"),
                "category": step.get("category", "step"),
                "step_number": step.get("step_number"),
                "status": step.get("status", "review"),
                "source_start": format_timestamp(min((s[0] for s in _segs(step)), default=0.0)),
            }
        )
    dest.mkdir(parents=True, exist_ok=True)
    csv_path = dest / "upload_kit.csv"
    fields = ["file", "web_16x9_file", "title", "description", "hashtags", "duration_sec", "category",
              "step_number", "status", "source_start"]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as fh:  # BOM so Excel shows UTF-8 correctly
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    json_path = dest / "upload_kit.json"
    json_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")

    entries = [(min(s[0] for s in _segs(st)), clip_label(st)) for st in steps if _segs(st) and st.get("category") != "tip"]
    lines, warning = youtube_chapters(entries)
    chapters_path = dest / "youtube_chapters.txt"
    header = "Paste into the long-form video's description (chapters for the full tutorial):\n\n"
    chapters_path.write_text(header + "\n".join(lines) + ("\n\n" + warning if warning else "") + "\n", encoding="utf-8")
    return {
        "upload_kit_csv": str(csv_path),
        "upload_kit_json": str(json_path),
        "youtube_chapters_path": str(chapters_path),
        "clip_count": len(rows),
        # Only surface the warning when there were enough steps for chapters but some were too short;
        # with 1-2 steps there is nothing to fix (the note is still in the file).
        "chapters_warning": warning if len(entries) >= 3 else None,
    }


def _segs(step: dict[str, Any]) -> list[list[float]]:
    if step.get("segments"):
        return [[float(s[0]), float(s[1])] for s in step["segments"]]
    if step.get("start") is not None and step.get("end") is not None:
        return [[float(step["start"]), float(step["end"])]]
    return []


# ---------------------------------------------------------------- condensed edit


def _probe_signature(path: Path) -> tuple[Any, ...]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,pix_fmt",
         "-of", "json", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    streams = json.loads(proc.stdout or "{}").get("streams", [])
    return tuple(sorted(tuple(sorted((k, str(v)) for k, v in s.items())) for s in streams))


def _duration(path: Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def _ffmeta_escape(text: str) -> str:
    out = text
    for ch in ("\\", "=", ";", "#", "\n"):
        out = out.replace(ch, "\\" + ch)
    return out


def concat_clips(
    files: list[Path],
    titles: list[str],
    output: Path,
) -> dict[str, Any]:
    """Join rendered clips into one video with embedded chapter markers.

    Clips from one project share codec/size/fps, so they are joined losslessly (stream copy); if they
    don't match (e.g. mixed encoders), the join is re-encoded instead.
    """
    durations = [_duration(f) for f in files]
    uniform = len({_probe_signature(f) for f in files}) == 1
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        list_file = tmp_dir / "list.txt"
        list_file.write_text(
            "".join(f"file '{f.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n" for f in files),
            encoding="utf-8",
        )
        meta_file = tmp_dir / "chapters.ffmeta"
        lines = [";FFMETADATA1"]
        t = 0.0
        chapters: list[dict[str, Any]] = []
        for title, dur in zip(titles, durations):
            lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(t * 1000)}", f"END={int((t + dur) * 1000)}",
                      f"title={_ffmeta_escape(title)}"]
            chapters.append({"start_sec": round(t, 2), "title": title})
            t += dur
        meta_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        partial = output.with_name(f".{output.stem}.partial{output.suffix}")
        base = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-i", str(meta_file), "-map", "0", "-map_metadata", "1", "-map_chapters", "1"]
        codec = ["-c", "copy"] if uniform else ["-c:v", "libx264", "-preset", "medium", "-crf", "20",
                                                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
        proc = subprocess.run([*base, *codec, "-movflags", "+faststart", str(partial)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0 or not partial.exists():
            partial.unlink(missing_ok=True)
            raise RuntimeError(f"Joining clips failed:\n{proc.stderr[-1500:]}")
        os.replace(partial, output)
    return {
        "path": str(output),
        "duration_sec": round(_duration(output), 2),
        "mode": "copy" if uniform else "reencode",
        "chapters": chapters,
        "youtube_chapters": youtube_chapters([(c["start_sec"], c["title"]) for c in chapters])[0],
    }
