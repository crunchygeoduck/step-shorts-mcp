"""Local transcription using faster-whisper with JSON caching."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .media import format_timestamp, inspect_video

# progress_cb(done, total, message) — used to forward MCP progress notifications.
ProgressCallback = Callable[[float, float, str], None]


def _decode_audio_ffmpeg(video_path: Path, sample_rate: int = 16000) -> np.ndarray:
    """Decode audio to 16kHz mono float32 PCM via FFmpeg (avoids PyAV version issues)."""
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-threads",
        "0",
        "-i",
        str(video_path),
        "-f",
        "f32le",
        "-ac",
        "1",
        "-acodec",
        "pcm_f32le",
        "-ar",
        str(sample_rate),
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-1500:]
        raise RuntimeError(f"FFmpeg audio decode failed:\n{err}")
    return np.frombuffer(proc.stdout, dtype=np.float32)


_CUDA_DLL_DIRS_ADDED = False

# Resolved when model_size="auto": best accuracy that still runs comfortably on each device.
AUTO_MODEL = {"cuda": "large-v3-turbo", "cpu": "small"}


def _register_pip_cuda_libs() -> None:
    """Make CUDA runtime libraries from the optional `[gpu]` pip extra visible to CTranslate2.

    `pip install step-shorts-mcp[gpu]` installs nvidia-cublas-cu12 / nvidia-cudnn-cu12 into
    site-packages/nvidia/*/bin (Windows) or */lib (Linux), which are NOT on the DLL search path by default.
    """
    global _CUDA_DLL_DIRS_ADDED
    if _CUDA_DLL_DIRS_ADDED:
        return
    _CUDA_DLL_DIRS_ADDED = True
    try:
        import nvidia  # type: ignore[import-not-found]
    except ImportError:
        return
    roots = [Path(p) for p in getattr(nvidia, "__path__", [])]
    if os.name == "nt":
        for root in roots:
            for bin_dir in root.glob("*/bin"):
                try:
                    os.add_dll_directory(str(bin_dir))
                except (OSError, AttributeError):
                    pass
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    else:
        import ctypes

        # LD_LIBRARY_PATH can't change after startup, so preload by absolute path instead.
        for pattern in ("cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12", "cudnn/lib/libcudnn*.so.9"):
            for root in roots:
                for lib in sorted(root.glob(pattern)):
                    try:
                        ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass


def _detect_device() -> tuple[str, str]:
    """Pick CUDA float16 only if a CUDA GPU AND the cuBLAS/cuDNN runtime libraries load; else CPU int8.

    `ctranslate2.get_cuda_device_count()` can be > 0 even when cublas64_12.dll is missing, so the
    libraries are loaded explicitly before choosing CUDA.
    """
    try:
        import ctypes

        _register_pip_cuda_libs()
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            if os.name == "nt":
                ctypes.CDLL("cublas64_12.dll")
                ctypes.CDLL("cudnn64_9.dll")
            else:
                ctypes.CDLL("libcublas.so.12")
                ctypes.CDLL("libcudnn.so.9")
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


def resolve_model_size(model_size: str, device: str) -> str:
    """Map 'auto' to the recommended model for the device; pass explicit names through."""
    name = (model_size or "auto").strip()
    return AUTO_MODEL.get(device, "small") if name == "auto" else name


def _cache_path_for(
    work_dir: Path,
    model_name: str,
    prompt_clean: str,
    language: str | None,
    beam_size: int,
) -> Path:
    # Defaults (auto language, beam 1) keep the historical filename so existing caches stay valid.
    parts = [f"transcript_{model_name}"]
    if language:
        parts.append(f"l{language}")
    if beam_size != 1:
        parts.append(f"b{beam_size}")
    if prompt_clean:
        parts.append("p" + hashlib.sha256(prompt_clean.encode("utf-8")).hexdigest()[:8])
    return work_dir / ("_".join(parts) + ".json")


# The long-lived MCP server keeps the most recently used model loaded (large-v3-turbo takes a few
# seconds to load); only one is kept so VRAM/RAM use stays bounded.
_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}


def _load_model(model_name: str, device: str, compute_type: str):  # type: ignore[no-untyped-def]
    key = (model_name, device, compute_type)
    with _MODEL_LOCK:
        model = _MODEL_CACHE.get(key)
        if model is not None:
            return model
        _MODEL_CACHE.clear()
        from faster_whisper import WhisperModel

        try:
            model = WhisperModel(model_name, device=device, compute_type=compute_type, local_files_only=True)
        except Exception:
            model = WhisperModel(model_name, device=device, compute_type=compute_type)
        _MODEL_CACHE[key] = model
        return model


def release_model() -> None:
    """Drop the cached Whisper model (frees GPU memory)."""
    with _MODEL_LOCK:
        _MODEL_CACHE.clear()


def _run_transcription(
    model,  # type: ignore[no-untyped-def]
    audio: np.ndarray,
    language: str | None,
    prompt_clean: str,
    beam_size: int,
    progress_cb: ProgressCallback | None,
) -> tuple[list[dict[str, Any]], Any]:
    segments_iter, info = model.transcribe(
        audio,
        language=language,
        initial_prompt=prompt_clean or None,
        beam_size=max(1, int(beam_size)),
        word_timestamps=True,
        vad_filter=True,
    )
    total = float(getattr(info, "duration", 0.0) or len(audio) / 16000.0)
    segments: list[dict[str, Any]] = []
    for seg in segments_iter:
        words = []
        if seg.words:
            for w in seg.words:
                words.append(
                    {
                        "word": w.word.strip(),
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                    }
                )
        segments.append(
            {
                "id": seg.id,
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": seg.text.strip(),
                "words": words,
            }
        )
        if progress_cb:
            progress_cb(min(float(seg.end), total), total, "Transcribing")
    return segments, info


def transcribe_video(
    video_path: str | Path,
    output_dir: str | Path | None = None,
    model_size: str = "auto",
    language: str | None = None,
    initial_prompt: str | None = None,
    beam_size: int = 1,
    force: bool = False,
    progress_cb: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Transcribe a video with word-level timestamps and cache to transcript.json.

    `model_size="auto"` uses large-v3-turbo on a working NVIDIA GPU and `small` on CPU.
    Passing a short business/domain glossary in `initial_prompt` (e.g. company name,
    product names, trade terms) significantly improves transcription accuracy with zero latency cost.
    """
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Video not found: {path}")

    work_dir = Path(output_dir).expanduser().resolve() if output_dir else path.parent / f"{path.stem}_work"
    work_dir.mkdir(parents=True, exist_ok=True)
    prompt_clean = (initial_prompt or "").strip()
    src_stat = path.stat()

    device, compute_type = _detect_device()
    model_name = resolve_model_size(model_size, device)
    cache_path = _cache_path_for(work_dir, model_name, prompt_clean, language, int(beam_size))

    if cache_path.exists() and not force:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        same_source = cached.get("source_size") in (None, src_stat.st_size)
        if same_source:
            return {
                "transcript_json_path": str(cache_path),
                "cached": True,
                "model_size": cached.get("model_size", model_name),
                "language": cached.get("language"),
                "segment_count": len(cached.get("segments", [])),
                "readable_transcript": format_readable_transcript(cached.get("segments", [])),
            }

    if not inspect_video(path)["has_audio"]:
        raise ValueError(f"{path.name} has no audio track, so there is nothing to transcribe.")

    audio = _decode_audio_ffmpeg(path)
    fallback_note: str | None = None
    try:
        model = _load_model(model_name, device, compute_type)
        segments, info = _run_transcription(model, audio, language, prompt_clean, beam_size, progress_cb)
    except Exception as exc:
        if device != "cuda":
            raise
        # cuDNN/cuBLAS can still fail at first use (driver mismatch, out of VRAM) — retry on CPU.
        fallback_note = f"CUDA transcription failed ({type(exc).__name__}: {exc}); fell back to CPU int8."
        release_model()
        device, compute_type = "cpu", "int8"
        if model_size == "auto":
            model_name = resolve_model_size("auto", "cpu")
            cache_path = _cache_path_for(work_dir, model_name, prompt_clean, language, int(beam_size))
        model = _load_model(model_name, device, compute_type)
        segments, info = _run_transcription(model, audio, language, prompt_clean, beam_size, progress_cb)

    payload = {
        "video_path": str(path),
        "source_size": src_stat.st_size,
        "model_size": model_name,
        "device": device,
        "language": info.language,
        "language_probability": round(float(info.language_probability), 3),
        "segments": segments,
    }
    tmp_path = cache_path.with_suffix(".json.partial")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, cache_path)

    result: dict[str, Any] = {
        "transcript_json_path": str(cache_path),
        "cached": False,
        "device": device,
        "model_size": model_name,
        "language": info.language,
        "segment_count": len(segments),
        "readable_transcript": format_readable_transcript(segments),
    }
    if fallback_note:
        result["warning"] = fallback_note
    return result


def format_readable_transcript(
    segments: list[dict[str, Any]],
    scene_cuts: list[float] | None = None,
    pause_threshold_sec: float = 2.0,
) -> str:
    """Format segments as compact timestamped lines with pause & scene-cut boundary markers.

    Cuts in the gap before a segment become a boundary marker above it; cuts that happen while
    someone is talking are kept too, as a "(mid-speech)" marker below that segment's line.
    """
    cuts = sorted(scene_cuts or [])
    cut_idx = 0
    lines: list[str] = []
    prev_end: float | None = None

    for seg in segments:
        seg_start = float(seg["start"])
        seg_end = float(seg["end"])
        text = seg.get("text", "").strip()
        if not text:
            continue

        # Every not-yet-reported cut up to just after this segment starts is a boundary cut.
        boundary_cuts: list[float] = []
        while cut_idx < len(cuts) and cuts[cut_idx] <= seg_start + 0.5:
            boundary_cuts.append(cuts[cut_idx])
            cut_idx += 1

        pause_dur = (seg_start - prev_end) if prev_end is not None else 0.0
        has_pause = pause_dur >= pause_threshold_sec
        has_cut = len(boundary_cuts) > 0

        if has_cut and has_pause:
            lines.append(
                f"--- [SCENE CUT + PAUSE {pause_dur:.1f}s @ {format_timestamp(boundary_cuts[-1])}] ---"
            )
        elif has_cut:
            lines.append(f"--- [SCENE CUT @ {format_timestamp(boundary_cuts[-1])}] ---")
        elif has_pause:
            lines.append(f"--- [PAUSE {pause_dur:.1f}s @ {format_timestamp(seg_start)}] ---")

        start_str = format_timestamp(seg_start)
        end_str = format_timestamp(seg_end)
        lines.append(f"[{start_str} - {end_str}] ({seg_start:.1f}s-{seg_end:.1f}s) {text}")

        # Cuts while this segment is being spoken (but not in its last 0.5s, which count as the next boundary).
        mid_cuts: list[float] = []
        while cut_idx < len(cuts) and cuts[cut_idx] < seg_end - 0.5:
            mid_cuts.append(cuts[cut_idx])
            cut_idx += 1
        for cut in mid_cuts:
            lines.append(f"--- [SCENE CUT (mid-speech) @ {format_timestamp(cut)}] ---")
        prev_end = seg_end

    return "\n".join(lines)
