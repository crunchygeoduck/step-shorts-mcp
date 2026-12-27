"""Subprocess bridge to Factory Speech Cleaner (crunchygeoduck/speech-isolator) with FFmpeg fallback.

Runs speech-isolator in its own Python 3.11 / PyTorch .venv or portable EXE so there is
zero dependency conflict with step-shorts-mcp's lightweight Python 3.12 environment.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def resolve_speech_isolator(explicit_path: str | Path | None = None) -> tuple[str, list[str]] | None:
    """Locate a local speech-isolator repo (.venv + main.py) or portable CLI executable.

    Returns (mode, base_cmd) or None if not found.
    """
    candidates: list[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path).expanduser().resolve())

    repo_parent = Path(__file__).resolve().parents[3]
    candidates.extend(
        [
            repo_parent / "speech-isolator",
            repo_parent / "FactorySpeechCleaner",
            Path.home() / "speech-isolator",
            Path.home() / "FactorySpeechCleaner",
        ]
    )

    for cand in candidates:
        if not cand.exists():
            continue
        # Direct executable path (e.g. speech-isolator CLI exe)
        if cand.is_file() and cand.suffix.lower() in {".exe", ""}:
            return ("exe", [str(cand)])
        # Source repo with .venv + main.py
        if cand.is_dir():
            main_py = cand / "main.py"
            win_py = cand / ".venv" / "Scripts" / "python.exe"
            unix_py = cand / ".venv" / "bin" / "python"
            if main_py.is_file() and win_py.is_file():
                return ("venv", [str(win_py), str(main_py)])
            if main_py.is_file() and unix_py.is_file():
                return ("venv", [str(unix_py), str(main_py)])
            # Direct main.py with a system Python 3.11 (py launcher on Windows, python3.11 elsewhere)
            if main_py.is_file():
                if os.name == "nt" and shutil.which("py"):
                    return ("py311", ["py", "-3.11", str(main_py)])
                py311 = shutil.which("python3.11")
                if py311:
                    return ("py311", [py311, str(main_py)])
    return None


def _ffmpeg_fallback_clean(
    src_path: Path,
    target_path: Path,
    strength: int,
) -> dict[str, Any]:
    """Lightweight FFmpeg speech cleanup fallback when speech-isolator is not installed."""
    nr = round(4.0 + (max(0, min(100, strength)) / 100.0) * 10.0, 1)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-i",
        str(src_path),
        "-c:v",
        "copy",
        "-af",
        f"highpass=f=80:p=2,afftdn=nr={nr}:nf=-35:tn=1",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(target_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg fallback speech cleanup failed:\n{proc.stderr[-1500:]}")
    return {
        "input_video_path": str(src_path),
        "cleaned_video_path": str(target_path),
        "backend": "ffmpeg-afftdn-fallback",
        "strength": strength,
        "cached": False,
    }


ISOLATOR_BACKEND = "speech-isolator"
FALLBACK_BACKEND = "ffmpeg-afftdn-fallback"


def _cache_meta_path(cleaned_path: Path) -> Path:
    # Not "<file>.json": speech-isolator writes its own report there.
    return cleaned_path.with_name(cleaned_path.name + ".step_shorts.json")


def _fallback_warning(reason: str) -> str:
    return (
        f"{reason} Used the basic FFmpeg noise-reduction fallback (highpass + afftdn) instead of "
        "MossFormer2/DeepFilterNet3. Set `speech_isolator_path` in brand.json to your local "
        "speech-isolator folder for factory-grade cleaning."
    )


def clean_speech_video(
    video_path: str | Path,
    output_dir: str | Path | None = None,
    strength: int = 50,
    engine: str = "auto",
    speech_isolator_path: str | Path | None = None,
    overwrite: bool = False,
    fallback_ffmpeg: bool = True,
) -> dict[str, Any]:
    """Isolate speech in a noisy factory/workshop video using speech-isolator (or FFmpeg fallback).

    Preserves the original video stream untouched and outputs `<stem>_CLEAN<ext>`.
    The cached output is reused only if it was made by the same backend, strength, engine, and source file;
    a cached FFmpeg-fallback result is automatically redone once speech-isolator becomes available.
    Any fallback is reported in a `warning` field.
    """
    src_path = Path(video_path).expanduser().resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Video not found: {src_path}")

    strength_clamped = max(0, min(100, int(strength)))
    out_dir = Path(output_dir).expanduser().resolve() if output_dir else src_path.parent / f"{src_path.stem}_work"
    out_dir.mkdir(parents=True, exist_ok=True)
    expected_out = out_dir / f"{src_path.stem}_CLEAN{src_path.suffix.lower()}"
    meta_path = _cache_meta_path(expected_out)
    src_size = src_path.stat().st_size

    resolved = resolve_speech_isolator(speech_isolator_path)
    wanted_backend = ISOLATOR_BACKEND if resolved else FALLBACK_BACKEND

    if expected_out.exists() and not overwrite:
        cache_meta: dict[str, Any] | None = None
        if meta_path.exists():
            try:
                cache_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                cache_meta = None
        if (
            cache_meta
            and cache_meta.get("backend_kind") == wanted_backend
            and cache_meta.get("strength") == strength_clamped
            and cache_meta.get("source_size") == src_size
            and (wanted_backend == FALLBACK_BACKEND or cache_meta.get("engine_requested") == engine)
        ):
            result = {
                "input_video_path": str(src_path),
                "cleaned_video_path": str(expected_out),
                "backend": cache_meta.get("backend", wanted_backend),
                "strength": strength_clamped,
                "cached": True,
            }
            if cache_meta.get("warning"):
                result["warning"] = cache_meta["warning"]
            return result
        # Stale, unknown (legacy cache without metadata), or made by a different backend: redo it.
        overwrite = True

    def _write_meta(result: dict[str, Any], backend_kind: str) -> dict[str, Any]:
        meta_path.write_text(
            json.dumps(
                {
                    "backend_kind": backend_kind,
                    "backend": result.get("backend"),
                    "strength": strength_clamped,
                    "engine_requested": engine,
                    "source_size": src_size,
                    "warning": result.get("warning"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return result

    if resolved is None:
        if fallback_ffmpeg:
            res = _ffmpeg_fallback_clean(src_path, expected_out, strength_clamped)
            res["warning"] = _fallback_warning("speech-isolator was not found.")
            return _write_meta(res, FALLBACK_BACKEND)
        raise FileNotFoundError(
            "speech-isolator not found. Set `speech_isolator_path` in brand.json to your "
            "local crunchygeoduck/speech-isolator folder."
        )

    mode, base_cmd = resolved
    cmd = [
        *base_cmd,
        str(src_path),
        "--output",
        str(out_dir),
        "--strength",
        str(strength_clamped),
        "--engine",
        engine,
    ]
    if overwrite:
        cmd.append("--overwrite")
        expected_out.unlink(missing_ok=True)

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not expected_out.exists():
        err_tail = (proc.stderr or proc.stdout or "")[-800:]
        if fallback_ffmpeg:
            res = _ffmpeg_fallback_clean(src_path, expected_out, strength_clamped)
            res["speech_isolator_error"] = err_tail
            res["warning"] = _fallback_warning(
                f"speech-isolator ({mode}) failed with exit code {proc.returncode}."
            )
            # Recorded as a fallback, so the next call retries speech-isolator.
            return _write_meta(res, FALLBACK_BACKEND + "-after-error")
        raise RuntimeError(
            f"speech-isolator ({mode}) failed with exit code {proc.returncode}:\n"
            f"{(proc.stderr or proc.stdout)[-1500:]}"
        )

    report_path = expected_out.with_suffix(expected_out.suffix + ".json")
    report_data = None
    if report_path.exists():
        try:
            report_data = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception:
            report_data = None

    result = {
        "input_video_path": str(src_path),
        "cleaned_video_path": str(expected_out),
        "backend": f"speech-isolator ({mode})",
        "engine": (report_data or {}).get("engine", engine),
        "strength": strength_clamped,
        "cached": False,
        "report": report_data,
    }
    return _write_meta(result, ISOLATOR_BACKEND)
