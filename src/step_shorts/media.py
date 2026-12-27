"""Media inspection, YouTube download, silence detection, and keyframe contact sheets."""

from __future__ import annotations

import json
import math
import re
import subprocess
import functools
import os
import shutil
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def default_videos_dir() -> Path:
    """Default video inbox: ~/Videos if it exists, else ~/Downloads, else the home folder.

    Never the process working directory — MCP clients like Claude Desktop launch servers from
    unpredictable (often read-only) folders.
    """
    for cand in (Path.home() / "Videos", Path.home() / "Downloads"):
        if cand.is_dir():
            return cand
    return Path.home()


def list_videos(directory: str | Path | None = None, limit: int = 20) -> dict[str, Any]:
    """List video files in a folder sorted newest-first so users don't have to copy-paste paths."""
    if directory:
        search_dir = Path(directory).expanduser().resolve()
    else:
        search_dir = default_videos_dir()

    if not search_dir.exists():
        return {"directory": str(search_dir), "exists": False, "videos": []}

    found: list[Path] = [
        p
        for p in search_dir.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ]
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    items = []
    for p in found[: max(1, int(limit))]:
        st = p.stat()
        items.append(
            {
                "filename": p.name,
                "path": str(p),
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            }
        )

    return {
        "directory": str(search_dir),
        "exists": True,
        "count": len(items),
        "videos": items,
    }


# ---------------------------------------------------------------- FFmpeg preflight

_INSTALL_HINT = {
    "win32": "Install it with `winget install Gyan.FFmpeg` (full build) and restart Claude.",
    "darwin": "Install it with `brew install ffmpeg` and restart Claude.",
}.get(sys.platform, "Install it with your package manager (e.g. `sudo apt install ffmpeg`) and restart Claude.")

# Filters the renderer relies on. `zscale` is only needed for HDR sources (tone-mapping).
REQUIRED_FILTERS = ("subtitles", "loudnorm", "ebur128", "blackdetect", "freezedetect", "atempo", "afade", "apad")
OPTIONAL_FILTERS = ("zscale", "tonemap")


@functools.lru_cache(maxsize=1)
def ffmpeg_capabilities() -> dict[str, Any]:
    """Locate ffmpeg/ffprobe and list the filters/encoders this build supports (cached per process)."""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    info: dict[str, Any] = {"ffmpeg": ffmpeg, "ffprobe": ffprobe, "version": None, "filters": [], "encoders": []}
    if not ffmpeg:
        return info
    ver = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, text=True, errors="replace")
    info["version"] = (ver.stdout.splitlines() or [""])[0].replace("ffmpeg version ", "").split(" Copyright")[0]
    flt = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, errors="replace")
    info["filters"] = sorted(
        {parts[1] for line in flt.stdout.splitlines() if len(parts := line.split()) >= 3 and "->" in parts[2]}
    )
    enc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, errors="replace")
    info["encoders"] = sorted(
        {parts[1] for line in enc.stdout.splitlines() if len(parts := line.split()) >= 2 and parts[0][:1] in "VA"}
    )
    return info


def has_filter(name: str) -> bool:
    return name in ffmpeg_capabilities()["filters"]


def require_ffmpeg(filters: tuple[str, ...] = ()) -> None:
    """Raise a clear, actionable error if ffmpeg/ffprobe (or a needed filter) is missing."""
    caps = ffmpeg_capabilities()
    missing_bins = [b for b in ("ffmpeg", "ffprobe") if not caps[b]]
    if missing_bins:
        raise RuntimeError(f"{' and '.join(missing_bins)} not found on PATH. {_INSTALL_HINT}")
    missing = [f for f in filters if f not in caps["filters"]]
    if missing:
        raise RuntimeError(
            f"Your FFmpeg build ({caps['version']}) lacks the filter(s) {', '.join(missing)}. "
            f"Install a full build. {_INSTALL_HINT}"
        )


class Cancelled(RuntimeError):
    """The user cancelled the job this FFmpeg process belonged to."""


def process_timeout_sec() -> float:
    """Upper bound for one FFmpeg/ffprobe process, so a hung process can't hang a job for good.

    Generous by default (2 h); override with STEP_SHORTS_FFMPEG_TIMEOUT (seconds, 0 = no limit).
    """
    raw = os.environ.get("STEP_SHORTS_FFMPEG_TIMEOUT", "").strip()
    try:
        return float(raw) if raw else 7200.0
    except ValueError:
        return 7200.0


def run_process(
    cmd: list[str],
    cwd: str | Path | None = None,
    text: bool = True,
    timeout: float | None = None,
    cancel: threading.Event | None = None,
) -> subprocess.CompletedProcess[Any]:
    """Run FFmpeg/ffprobe capturing output, with a timeout and optional cancellation.

    Unlike `subprocess.run`, the process is killed as soon as `cancel` is set (raises `Cancelled`) or the
    timeout passes (raises RuntimeError). A non-zero exit code is returned, not raised.
    """
    limit = process_timeout_sec() if timeout is None else timeout
    deadline = time.monotonic() + limit if limit and limit > 0 else None
    if cancel is not None and cancel.is_set():
        raise Cancelled("Cancelled")
    kwargs: dict[str, Any] = {"encoding": "utf-8", "errors": "replace"} if text else {}
    proc = subprocess.Popen(
        cmd, cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs,
    )
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=0.25 if cancel is not None else 1.0)
                return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    raise Cancelled("Cancelled") from None
                if deadline is not None and time.monotonic() > deadline:
                    raise RuntimeError(
                        f"{Path(cmd[0]).name} did not finish within {limit:g} s and was stopped "
                        "(raise STEP_SHORTS_FFMPEG_TIMEOUT if this video really needs longer)."
                    ) from None
    finally:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.communicate(timeout=5)
            except Exception:
                pass


@functools.lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """True when an NVIDIA GPU can really encode H.264 here (full FFmpeg builds list h264_nvenc on any PC)."""
    caps = ffmpeg_capabilities()
    if not caps["ffmpeg"] or "h264_nvenc" not in caps["encoders"]:
        return False
    try:
        proc = run_process(
            [caps["ffmpeg"], "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:r=30:d=0.2",
             "-c:v", "h264_nvenc", "-f", "null", "-"],
            timeout=30,
        )
    except (OSError, RuntimeError):
        return False
    return proc.returncode == 0


def resolve_encoder(encoder: str | None) -> str:
    """'auto' -> 'nvenc' when the GPU encoder works, else 'cpu'."""
    if encoder == "nvenc":
        return "nvenc"
    if encoder == "auto":
        return "nvenc" if nvenc_available() else "cpu"
    return "cpu"


def default_render_workers(encoder: str) -> int:
    """Parallel clips per batch: libx264 already uses every core, so a few at a time is plenty."""
    cores = os.cpu_count() or 4
    if encoder == "nvenc":
        return max(1, min(3, cores // 2))
    return max(1, min(4, cores // 4))


def _run(cmd: list[str], cwd: Path | None = None, cancel: threading.Event | None = None) -> subprocess.CompletedProcess[str]:
    result = run_process(cmd, cwd=cwd, cancel=cancel)
    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(cmd)}\n"
            f"STDERR:\n{result.stderr[-2000:]}"
        )
    return result


FONTS_DIR = Path(__file__).resolve().parent / "fonts"
CAPTION_FONT_FILE = FONTS_DIR / "Inter-Bold.ttf"
CAPTION_FONT_FAMILY = "Inter"


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load the bundled Inter font (identical on Windows/macOS/Linux), falling back to system fonts."""
    candidates = (
        [
            str(FONTS_DIR / "Inter-ExtraBold.ttf"),
            str(CAPTION_FONT_FILE),
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
        if bold
        else [
            str(CAPTION_FONT_FILE),
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(int(mins), 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:05.2f}"
    return f"{mins:02d}:{secs:05.2f}"


def inspect_video(video_path: str | Path) -> dict[str, Any]:
    """Return video metadata using ffprobe."""
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Video not found: {path}")
    require_ffmpeg()

    proc = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    data = json.loads(proc.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = None
    fps_rational = None
    if video_stream:
        for key in ("avg_frame_rate", "r_frame_rate"):
            raw = str(video_stream.get(key) or "")
            num, _, den = raw.partition("/")
            try:
                value = float(num) / float(den or 1)
            except (ValueError, ZeroDivisionError):
                continue
            if value > 0:
                fps = round(value, 3)
                fps_rational = raw if den else f"{num}/1"
                break

    duration = float(fmt.get("duration") or (video_stream or {}).get("duration") or 0.0)
    coded_w = int(video_stream["width"]) if video_stream and "width" in video_stream else 0
    coded_h = int(video_stream["height"]) if video_stream and "height" in video_stream else 0

    # Phones store sideways video + a rotation flag; FFmpeg auto-rotates when decoding, so report the
    # displayed orientation (what the filters and the viewer actually see).
    rotation = 0
    vs = video_stream or {}
    for sd in vs.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rotation = int(round(float(sd["rotation"])))
            except (TypeError, ValueError):
                pass
    if not rotation and str((vs.get("tags") or {}).get("rotate", "")).lstrip("-").isdigit():
        rotation = int(vs["tags"]["rotate"])
    rotation %= 360

    sar_num, sar_den = 1, 1
    sar_raw = str(vs.get("sample_aspect_ratio") or "1:1")
    if ":" in sar_raw:
        try:
            sar_num, sar_den = (int(x) for x in sar_raw.split(":", 1))
            if sar_num <= 0 or sar_den <= 0:
                sar_num, sar_den = 1, 1
        except ValueError:
            pass
    disp_w = int(round(coded_w * sar_num / sar_den)) if coded_w else 0
    width, height = (coded_h, disp_w) if rotation in (90, 270) else (disp_w, coded_h)

    transfer = vs.get("color_transfer")
    is_hdr = transfer in ("smpte2084", "arib-std-b67")

    return {
        "path": str(path),
        "filename": path.name,
        "duration_sec": round(duration, 2),
        "duration_formatted": format_timestamp(duration),
        "width": width,
        "height": height,
        "aspect_ratio": round(width / height, 3) if width and height else None,
        "fps": fps,
        "fps_rational": fps_rational,
        "orientation": "portrait" if height > width else ("square" if height == width else "landscape"),
        "rotation": rotation,
        "coded_width": coded_w,
        "coded_height": coded_h,
        "sample_aspect_ratio": f"{sar_num}:{sar_den}",
        "pix_fmt": vs.get("pix_fmt"),
        "color_transfer": transfer,
        "color_primaries": vs.get("color_primaries"),
        "color_space": vs.get("color_space"),
        "is_hdr": is_hdr,
        "has_audio": audio_stream is not None,
        "audio_channels": int(audio_stream.get("channels") or 0) if audio_stream else 0,
        "video_codec": video_stream.get("codec_name") if video_stream else None,
        "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
        "size_mb": round(path.stat().st_size / (1024 * 1024), 2),
    }


def download_video(
    url: str,
    output_dir: str | Path | None = None,
    max_height: int = 1080,
) -> dict[str, Any]:
    """Download a video (e.g. from YouTube) as MP4 using yt-dlp."""
    import yt_dlp

    dest_dir = Path(output_dir).expanduser().resolve() if output_dir else default_videos_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)

    ydl_opts: dict[str, Any] = {
        # H.264 first: YouTube's default AV1/VP9 can't be stream-copied into web clips that play on
        # older iPhones/Safari, and many editors import H.264 far more smoothly.
        "format": (
            f"bestvideo[height<={max_height}][vcodec^=avc1]+bestaudio[ext=m4a]"
            f"/bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]"
            f"/best[height<={max_height}][ext=mp4]/best"
        ),
        "merge_output_format": "mp4",
        "outtmpl": str(dest_dir / "%(title).80s [%(id)s].%(ext)s"),
        "restrictfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        filepath = Path(ydl.prepare_filename(info))
        if filepath.suffix.lower() != ".mp4":
            mp4_candidate = filepath.with_suffix(".mp4")
            if mp4_candidate.exists():
                filepath = mp4_candidate

    meta = inspect_video(filepath)
    meta["source_url"] = url
    meta["title"] = info.get("title")
    meta["uploader"] = info.get("uploader")
    return meta


def detect_dead_air(
    video_path: str | Path,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    noise_db: float = -32.0,
    min_silence_sec: float = 1.5,
) -> dict[str, Any]:
    """Detect silent spans using FFmpeg silencedetect."""
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Video not found: {path}")
    if not inspect_video(path)["has_audio"]:
        raise ValueError(f"{path.name} has no audio track, so there is no silence to detect.")

    cmd = ["ffmpeg", "-hide_banner"]
    if start_sec > 0:
        cmd += ["-ss", f"{start_sec:.3f}"]
    cmd += ["-i", str(path)]
    if end_sec is not None and end_sec > start_sec:
        cmd += ["-t", f"{end_sec - start_sec:.3f}"]
    cmd += [
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence_sec}",
        "-f",
        "null",
        "-",
    ]

    proc = run_process(cmd)
    stderr = proc.stderr
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg silence detection failed:\n{stderr[-1500:]}")

    silences: list[dict[str, float | str]] = []
    current_start: float | None = None

    for line in stderr.splitlines():
        m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_start:
            current_start = float(m_start.group(1)) + start_sec
            continue
        m_end = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if m_end and current_start is not None:
            s_end = float(m_end.group(1)) + start_sec
            s_dur = float(m_end.group(2))
            silences.append(
                {
                    "start": round(current_start, 2),
                    "end": round(s_end, 2),
                    "duration": round(s_dur, 2),
                    "range": f"{format_timestamp(current_start)} - {format_timestamp(s_end)}",
                }
            )
            current_start = None

    return {
        "video_path": str(path),
        "noise_db": noise_db,
        "min_silence_sec": min_silence_sec,
        "silence_count": len(silences),
        "silences": silences,
    }


def detect_dead_channel(
    video_path: str | Path,
    windows: list[tuple[float, float]],
    max_window_sec: float = 20.0,
    dead_db: float = 25.0,
) -> str | None:
    """Detect a stereo track whose voice is on one channel only (lapel mic plugged into one side).

    Returns "left"/"right" (the channel to keep) or None when both channels carry the audio.
    """
    path = Path(video_path).expanduser().resolve()
    sums = {1: [], 2: []}
    for start, end in windows[:3]:
        dur = min(max_window_sec, max(0.5, end - start))
        proc = run_process(
            ["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(path), "-vn",
             "-af", "astats=measure_perchannel=RMS_level:measure_overall=none", "-f", "null", "-"],
        )
        chan = 0
        for line in proc.stderr.splitlines():
            m = re.search(r"Channel:\s*(\d+)", line)
            if m:
                chan = int(m.group(1))
                continue
            m = re.search(r"RMS level dB:\s*(-?inf|-?[0-9.]+)", line)
            if m and chan in sums:
                val = m.group(1)
                sums[chan].append(-200.0 if "inf" in val else float(val))
    if not sums[1] or not sums[2] or sums.get(3):
        return None
    left, right = max(sums[1]), max(sums[2])
    if max(left, right) < -60:
        return None  # silence everywhere: nothing to fix
    if left - right >= dead_db:
        return "left"
    if right - left >= dead_db:
        return "right"
    return None


def motion_energy(video_path: str | Path, start: float, end: float, fps: float = 4.0) -> float:
    """Mean absolute frame-to-frame change (0-255 scale, 160x90 grayscale) — ~1 static tripod shot,
    5+ hands/tools moving. Used to tell dead air (cut it) from silent demonstrations (keep them)."""
    import numpy as np

    path = Path(video_path).expanduser().resolve()
    proc = run_process(
        ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{max(0.3, end - start):.3f}", "-i", str(path),
         "-vf", f"fps={fps},scale=160:90,format=gray", "-f", "rawvideo", "-"],
        text=False,
    )
    frames = np.frombuffer(proc.stdout, np.uint8)
    if proc.returncode != 0 or frames.size < 2 * 160 * 90:
        return 0.0
    f = frames[: (frames.size // (160 * 90)) * 160 * 90].reshape(-1, 90, 160).astype(np.float32)
    return round(float(np.abs(np.diff(f, axis=0)).mean()), 2)


def default_work_dir(video_path: str | Path) -> Path:
    path = Path(video_path).expanduser().resolve()
    return path.parent / f"{path.stem}_work"


def _scene_cache_file(path: Path, threshold: float, min_gap_sec: float, sample_fps: float) -> Path:
    return default_work_dir(path) / f"scene_cuts_t{threshold:g}_g{min_gap_sec:g}_f{sample_fps:g}.json"


def detect_scene_cuts(
    video_path: str | Path,
    threshold: float = 0.35,
    min_gap_sec: float = 3.0,
    sample_fps: float = 2.0,
    use_cache: bool = True,
    cancel: threading.Event | None = None,
) -> list[float]:
    """Detect visual camera/scene cuts quickly by downscaling to 320px at low fps.

    Returns sorted timestamps (in seconds) of detected scene transitions. A full pass decodes the whole
    video (~1.5 min for a 33 min 1080p50 AV1 file), so results are cached in `<video>_work/` and reused
    while the file is unchanged.
    """
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Video not found: {path}")

    st = path.stat()
    cache_file = _scene_cache_file(path, threshold, min_gap_sec, sample_fps)
    if use_cache and cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("source_size") == st.st_size and cached.get("source_mtime") == round(st.st_mtime, 2):
                return [float(c) for c in cached.get("cuts", [])]
        except (OSError, ValueError):
            pass

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(path),
        "-vf",
        f"fps={sample_fps},scale=320:-2,select='gt(scene,{threshold})',showinfo",
        "-an",
        "-f",
        "null",
        "-",
    ]
    proc = run_process(cmd, cancel=cancel)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg scene detection failed:\n{proc.stderr[-1500:]}")

    cuts: list[float] = []
    for line in proc.stderr.splitlines():
        m = re.search(r"pts_time:\s*([0-9.]+)", line)
        if m:
            ts = round(float(m.group(1)), 2)
            if not cuts or (ts - cuts[-1]) >= min_gap_sec:
                cuts.append(ts)

    if use_cache:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(".json.partial")
            tmp.write_text(
                json.dumps({"source_size": st.st_size, "source_mtime": round(st.st_mtime, 2), "cuts": cuts}),
                encoding="utf-8",
            )
            os.replace(tmp, cache_file)
        except OSError:
            pass  # read-only video folder: just don't cache
    return cuts


def choose_keyframe_times(
    win_start: float,
    win_end: float,
    count: int,
    scene_cuts: list[float] | None = None,
) -> list[tuple[float, bool]]:
    """Pick contact-sheet timestamps: frames just after scene cuts first, evenly spaced frames to fill gaps.

    Returns sorted (timestamp, is_scene_cut_frame) pairs.
    """
    span = win_end - win_start
    count = max(1, count)
    even = [win_start + (i + 0.5) * span / count for i in range(count)]
    cuts = sorted(c for c in (scene_cuts or []) if win_start <= c < win_end - 0.5)
    if not cuts:
        return [(round(t, 2), False) for t in even]

    # Sample ~1s after each cut so the frame shows the new scene, not the transition.
    cut_frames = [min(c + 1.0, win_end - 0.1) for c in cuts]
    # Keep at most 2/3 of the sheet for cuts so long uncut stretches still get coverage.
    max_cut = max(1, (count * 2) // 3)
    if len(cut_frames) > max_cut:
        if max_cut == 1:
            cut_frames = [cut_frames[len(cut_frames) // 2]]
        else:
            idxs = sorted({round(i * (len(cut_frames) - 1) / (max_cut - 1)) for i in range(max_cut)})
            cut_frames = [cut_frames[i] for i in idxs]

    chosen: list[tuple[float, bool]] = [(t, True) for t in cut_frames]
    min_gap = span / (count * 2)
    for t in even:
        if len(chosen) >= count:
            break
        if all(abs(t - c) >= min_gap for c, _ in chosen):
            chosen.append((t, False))
    return sorted((round(t, 2), is_cut) for t, is_cut in chosen)


def extract_keyframes(
    video_path: str | Path,
    output_dir: str | Path | None = None,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    max_frames: int = 16,
    columns: int = 4,
    thumb_width: int | None = None,
    scene_cuts: list[float] | None = None,
    max_long_edge: int = 1568,
    ruler: bool = True,
) -> dict[str, Any]:
    """Extract keyframes and stitch a timestamp-labeled JPEG contact sheet.

    Frames are placed just after detected `scene_cuts` (marked "CUT") with evenly spaced frames filling
    the gaps. The sheet is capped at `max_long_edge` px (Claude downscales anything larger anyway) and saved
    as JPEG to keep the MCP payload small. Ideal for multimodal LLMs to inspect physical demos in one image.
    """
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Video not found: {path}")

    meta = inspect_video(path)
    total_duration = meta["duration_sec"]
    win_start = max(0.0, float(start_sec))
    win_end = min(total_duration, float(end_sec)) if end_sec is not None else total_duration
    if win_end <= win_start:
        raise ValueError(f"Invalid window: start={win_start}, end={win_end}")

    count = max(1, min(int(max_frames), 24))
    picks = choose_keyframe_times(win_start, win_end, count, scene_cuts)
    cols = max(1, min(int(columns), len(picks)))
    pad = 12
    tw_target = int(thumb_width) if thumb_width else max(160, (max_long_edge - (cols + 1) * pad) // cols)

    out_dir = Path(output_dir).expanduser().resolve() if output_dir else path.parent / f"{path.stem}_work"
    out_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = out_dir / f"keyframes_{int(win_start)}s_{int(win_end)}s.jpg"

    thumbs: list[tuple[float, bool, Image.Image]] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        def grab(idx: int, ts: float) -> Path:
            frame_file = tmp_dir / f"frame_{idx:03d}.jpg"
            _run(
                [
                    "ffmpeg",
                    "-y",
                    "-threads",
                    "2",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={tw_target}:-2",
                    "-q:v",
                    "3",
                    str(frame_file),
                ]
            )
            return frame_file

        # Each grab is one seek + decode; running them side by side is ~3-4x faster than one after another.
        workers = max(1, min(len(picks), (os.cpu_count() or 4) // 2, 6))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            files = list(pool.map(lambda item: grab(item[0], item[1][0]), enumerate(picks)))
        for frame_file, (ts, is_cut) in zip(files, picks):
            if frame_file.exists():
                with Image.open(frame_file) as im:
                    thumbs.append((ts, is_cut, im.convert("RGB")))

    if not thumbs:
        raise RuntimeError("No keyframes could be extracted.")

    cols = max(1, min(cols, len(thumbs)))
    rows = math.ceil(len(thumbs) / cols)
    tw, th = thumbs[0][2].size
    label_h = 30
    header_h = 44

    sheet_w = cols * tw + (cols + 1) * pad
    sheet_h = header_h + rows * (th + label_h) + (rows + 1) * pad
    canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 22, 30))
    draw = ImageDraw.Draw(canvas)
    header_font = load_font(20, bold=True)
    label_font = load_font(16, bold=True)

    cut_count = sum(1 for _, is_cut, _ in thumbs if is_cut)
    draw.text(
        (pad, 10),
        f"{path.name}  |  {format_timestamp(win_start)} -> {format_timestamp(win_end)}  "
        f"({len(thumbs)} frames, {cut_count} after scene cuts)" + ("  |  ruler = crop_x_ratio" if ruler else ""),
        fill=(235, 240, 248),
        font=header_font,
    )

    ruler_font = load_font(13, bold=True)
    for idx, (ts, is_cut, img) in enumerate(thumbs):
        r, c = divmod(idx, cols)
        x = pad + c * (tw + pad)
        y = header_h + pad + r * (th + label_h + pad)
        canvas.paste(img.resize((tw, th)) if img.size != (tw, th) else img, (x, y))
        if ruler:
            # Horizontal position ruler so Claude can read crop_x_ratio / crop_keyframes values off the frame.
            for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                tx = x + int(round(frac * (tw - 1)))
                draw.line([(tx, y), (tx, y + 9)], fill=(255, 255, 255), width=2)
                lbl = f"{frac:g}".replace("0.", ".")
                lw = draw.textlength(lbl, font=ruler_font)
                lx = min(max(x + 1, tx - lw / 2), x + tw - lw - 1)
                draw.rectangle([lx - 2, y + 10, lx + lw + 2, y + 25], fill=(0, 0, 0))
                draw.text((lx, y + 10), lbl, fill=(255, 255, 255), font=ruler_font)
        draw.rectangle([x, y + th, x + tw, y + th + label_h], fill=(30, 36, 48))
        label = f"#{idx + 1}  {format_timestamp(ts)} ({ts:.1f}s)" + ("  CUT" if is_cut else "")
        draw.text((x + 8, y + th + 5), label, fill=(56, 189, 248) if is_cut else (250, 204, 21), font=label_font)

    if max(canvas.size) > max_long_edge:
        canvas.thumbnail((max_long_edge, max_long_edge), Image.Resampling.LANCZOS)
    canvas.save(sheet_path, format="JPEG", quality=85, optimize=True)

    return {
        "contact_sheet_path": str(sheet_path),
        "mime_type": "image/jpeg",
        "frame_count": len(thumbs),
        "timestamps": [ts for ts, _, _ in thumbs],
        "scene_cut_frames": [ts for ts, is_cut, _ in thumbs if is_cut],
        "window": {"start": round(win_start, 2), "end": round(win_end, 2)},
        "size_px": list(canvas.size),
    }
