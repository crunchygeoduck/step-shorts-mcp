"""MCP server exposing local video-to-step-shorts tools and 1-click prompts for Claude Desktop, Claude Code, and Antigravity."""

from __future__ import annotations

import base64
import concurrent.futures
import functools
import json
import subprocess
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Literal

import anyio.from_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent, TextContent

from .brand import load_brand_profile
from .media import (
    default_videos_dir,
    detect_dead_air as _detect_dead_air,
    detect_scene_cuts as _detect_scene_cuts,
    download_video as _download_video,
    extract_keyframes as _extract_keyframes,
    inspect_video as _inspect_video,
    list_videos as _list_videos,
)
from .media import ffmpeg_capabilities, nvenc_available
from .render import (
    DEFAULT_DURATION_LIMITS,
    StepSpec,
    render_condensed as _render_condensed,
    render_project as _render_project,
    render_step_shorts as _render_step_shorts,
)
from .speech_clean import clean_speech_video as _clean_speech_video
from .transcribe import (
    format_readable_transcript,
    transcribe_video as _transcribe_video,
)


def _image_content(path: str | Path, mime_type: str | None = None) -> ImageContent:
    p = Path(path)
    mime = mime_type or ("image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png")
    return ImageContent(
        type="image",
        data=base64.b64encode(p.read_bytes()).decode("ascii"),
        mimeType=mime,
    )


def _json(data: Any) -> str:
    """Compact JSON for tool results: indentation is pure token cost for the model reading them."""
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _progress_reporter(ctx: Context | None) -> Callable[[float, float, str], None] | None:
    """Bridge sync pipeline progress (running on an MCP worker thread) to MCP progress notifications."""
    if ctx is None:
        return None
    last_sent = [0.0]

    def report(done: float, total: float, message: str) -> None:
        now = time.monotonic()
        if now - last_sent[0] < 0.5 and done < total:
            return
        last_sent[0] = now
        try:
            anyio.from_thread.run(ctx.report_progress, float(done), float(total) if total else None, message)
        except Exception:
            pass  # progress is best-effort; never fail the tool over it

    return report


mcp = MCPServer(
    "step-shorts",
    instructions=(
        "Tools for turning long tutorial, how-to and hands-on demo videos into short-form clips "
        "(9:16 Shorts/Reels/TikTok, 4:5 or 1:1 feed posts, 16:9 condensed/web edits), a condensed edit with "
        "chapters, an upload kit, a review.html gallery, and an FCPXML timeline for DaVinci Resolve / Premiere.\n\n"
        "WORKFLOW:\n"
        "0) If the user didn't give an exact file path, call `list_videos` to find the newest video in their configured folder.\n"
        "1) Call `analyze_video` (auto-loads brand.json for business glossary initial_prompt, detects scene cuts & pauses, "
        "and returns both the boundary-marked transcript AND a keyframe contact sheet image — frames marked CUT were taken "
        "just after a scene cut). If the result contains `warnings`, tell the user (e.g. speech cleaning fell back to basic FFmpeg).\n"
        "2) Separate content into TWO buckets:\n"
        "   - Core Process Steps (`category='step'`): sequential how-to steps for the website & product pages.\n"
        "   - Bonus Pro-Tips / Mistakes to Avoid (`category='tip'`): standout 25-60s tips viewers appreciate.\n"
        "3) Propose the clip list showing each clip's FIRST sentence, LAST sentence, any jump-cut points, "
        "suggested `caption_fixes`, and anything you're considering dropping — wait for approval before rendering. "
        "When framing is uncertain for a clip, call `extract_keyframes` with that clip's start_sec/end_sec to check it.\n"
        "4) Call `render_step_shorts` (auto-loads brand.json colors/logo/caption_fixes, normalizes audio to -14 LUFS, "
        "de-click fades on jump cuts, writes editable project.json + review.html + timeline.fcpxml). "
        "If the result has `failed_clips`, report each error and fix the plan — the other clips were still rendered. "
        "Tell the user about any `warnings` (e.g. no transcript → no captions, title too long) and briefly mention "
        "`snapped_edges` (clip edges moved out of the middle of a word). "
        "Offer `launch_review_ui` so the user can watch, approve, and tweak clips in Step Shorts Studio (their browser; "
        "it also lists all projects and can start new ones on its own with the user's chosen AI model).\n"
        "5) For later tweaks, edit project.json and call `render_project` to incrementally re-render only changed clips. "
        "`render_condensed` joins the clips into one video with chapters (use aspect '16:9' for a condensed tutorial).\n\n"
        "HANDS-ON FOOTAGE (what makes these clips great):\n"
        "- Show the work big: for wide shots use `zoom` (1.33-1.78) on branded_letterbox/blur_bg, positioned with `crop_x_ratio`; "
        "read positions off the 0-1 ruler on contact sheets. When the action moves, add `crop_keyframes` [[source_sec, x], ...] (the clip starts at crop_x_ratio and pans to arrive at each keyframe).\n"
        "- Fast-forward long silent work (digging, mixing, drying) with a 3rd segment value, e.g. [312, 340, 4].\n"
        "- Add `callouts` for key specs the viewer must remember (measurements, materials, times), max ~6 words each.\n"
        "- Write a `description` and `hashtags` per clip for the upload kit.\n"
        "- Report `qa_issues`, `over_limits`/length warnings and `source_fixes` (rotation, HDR, one-sided mic) to the user.\n\n"
        "EDITORIAL & CONTEXT RULES (ALWAYS FOLLOW):\n"
        "- COMPLETE-ARC RULE: Every Short must be a self-contained Problem/Setup -> Explanation/Action -> Payoff/Result. "
        "Never end on a cliffhanger/setup line (e.g. 'I will demonstrate now...') and never start mid-thought (e.g. 'Because they are not...').\n"
        "- USE JUMP CUTS OVER SPLITTING: If a concept has a setup, a slow/rambling tangent in the middle, and a visual payoff later, "
        "DO NOT split it into two disconnected Shorts. Use `segments: [[start1, end1], [start2, end2]]` to cut out the tangent and stitch them into ONE cohesive Short.\n"
        "- USE BOUNDARY MARKERS: Pay close attention to `--- [SCENE CUT / PAUSE ...] ---` markers in the transcript—they usually mark natural step transitions. "
        "`(mid-speech)` cuts are camera changes while talking: avoid starting or ending a clip right on them.\n"
        "- FRAMING: For wide physical demos (ovens, grills, block layouts, tools, on-screen measurements), default to `branded_letterbox` or `blur_bg` so nothing gets cropped out.\n"
        "- CAPTION FIXES: Prefer multi-word phrases (e.g. 'screen the sand' -> 'screed the sand'). A single common word "
        "(e.g. 'screen', 'trail') is replaced everywhere it appears — only use single words for unambiguous misspellings, "
        "and only suggest adding fixes to brand.json when they apply to every video."
    ),
)


def tool(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Register an MCP tool whose failures reach the model with their real message.

    mcp 2.x hides the text of any exception other than ToolError ("Error executing tool X"), which
    leaves Claude unable to see FFmpeg errors or validation problems and self-correct.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ToolError:
            raise
        except Exception as exc:
            detail = str(exc).strip() or repr(exc)
            if not isinstance(exc, (FileNotFoundError, ValueError, RuntimeError, PermissionError)):
                tb = traceback.extract_tb(exc.__traceback__)[-1:] if exc.__traceback__ else []
                where = f" (at {Path(tb[0].filename).name}:{tb[0].lineno})" if tb else ""
                detail = f"{type(exc).__name__}{where}: {detail}"
            raise ToolError(detail) from exc

    mcp.tool()(wrapper)
    return fn


@mcp.prompt()
def edit_tutorial_into_shorts(video_path: str = "", focus: str = "steps_and_tips") -> str:
    """1-click prompt template for turning a long tutorial video into step Shorts and pro-tips."""
    target_step = (
        f"Analyze `{video_path}` using `analyze_video`."
        if video_path.strip()
        else "Call `list_videos` to find my newest tutorial video (ask me if there are multiple recent ones), then analyze it using `analyze_video`."
    )
    return (
        f"{target_step}\n\n"
        f"Focus mode: `{focus}`.\n"
        "1. Read the scene-cut/pause-marked transcript and visually inspect the returned keyframe contact sheet.\n"
        "2. Propose a structured list of self-contained Shorts:\n"
        "   - **Core Steps** (`category: 'step'`) covering each major stage of the process.\n"
        "   - **Bonus Pro-Tips / Gotchas** (`category: 'tip'`) for standout viewer-appreciated tips or warnings.\n"
        "3. Use multi-segment jump cuts (`segments: [[s1, e1], [s2, e2]]`) whenever a topic has a setup, "
        "a rambling middle, and a visual payoff—never split one thought into two broken-context clips.\n"
        "4. Present the proposed table with each clip's **first sentence**, **last sentence**, duration, "
        "any `caption_fixes` for Whisper typos, and any notable parts you're leaving out.\n"
        "5. Wait for my quick approval/tweaks before calling `render_step_shorts`, then tell me where `review.html` is saved."
    )


@tool
def list_videos(
    directory: str | None = None,
    brand_json_path: str | None = None,
    limit: int = 20,
) -> str:
    """List video files (newest first) in a folder or the default `videos_dir` from brand.json (fallback: ~/Videos)."""
    brand = load_brand_profile(brand_json_path)
    target_dir = directory or brand.videos_dir
    return _json(_list_videos(directory=target_dir, limit=limit))


@tool
def clean_speech(
    video_path: str,
    output_dir: str | None = None,
    strength: int | None = None,
    engine: str = "auto",
    speech_isolator_path: str | None = None,
    brand_json_path: str | None = None,
    overwrite: bool = False,
    fallback_ffmpeg: bool = True,
) -> str:
    """Isolate speech in noisy factory/workshop footage using crunchygeoduck/speech-isolator (MossFormer2/DeepFilterNet3) or FFmpeg fallback.

    Returns `cleaned_video_path` (<stem>_CLEAN<ext>) which preserves the original video stream and improves both Whisper accuracy and final Short audio.
    """
    brand = load_brand_profile(brand_json_path)
    res = _clean_speech_video(
        video_path=video_path,
        output_dir=output_dir,
        strength=strength if strength is not None else brand.speech_isolator_strength,
        engine=engine,
        speech_isolator_path=speech_isolator_path or brand.speech_isolator_path,
        overwrite=overwrite,
        fallback_ffmpeg=fallback_ffmpeg,
    )
    return _json(res)


@tool
def analyze_video(
    video_path: str,
    output_dir: str | None = None,
    initial_prompt: str | None = None,
    brand_json_path: str | None = None,
    model_size: str = "auto",
    beam_size: int = 1,
    language: str | None = None,
    max_frames: int = 16,
    detect_scenes: bool = True,
    clean_speech: bool | None = None,
    ctx: Context | None = None,
) -> list[TextContent | ImageContent]:
    """One-call analysis: optionally run factory speech isolation, inspect video, transcribe with brand.json glossary, detect scene cuts & pauses, and return the keyframe contact sheet image.

    `model_size="auto"` picks large-v3-turbo on a working NVIDIA GPU and `small` on CPU.
    The contact sheet favors frames just after scene cuts (labelled CUT) and fills gaps with evenly spaced frames.
    """
    progress = _progress_reporter(ctx)
    brand = load_brand_profile(brand_json_path)
    effective_prompt = initial_prompt if initial_prompt is not None else (brand.initial_prompt or None)
    should_clean = clean_speech if clean_speech is not None else brand.auto_clean_speech
    warnings: list[str] = []

    speech_clean_result: dict[str, Any] | None = None
    active_video_path = video_path
    if should_clean:
        if progress:
            progress(0, 100, "Cleaning speech audio")
        speech_clean_result = _clean_speech_video(
            video_path=video_path,
            output_dir=output_dir,
            strength=brand.speech_isolator_strength,
            speech_isolator_path=brand.speech_isolator_path,
        )
        active_video_path = speech_clean_result["cleaned_video_path"]
        if speech_clean_result.get("warning"):
            warnings.append(speech_clean_result["warning"])

    meta = _inspect_video(active_video_path)

    # Scene detection is CPU decode-bound and transcription is mostly GPU-bound, so run them side by side.
    scene_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="scene-cuts")
    scene_future = scene_pool.submit(_detect_scene_cuts, active_video_path) if detect_scenes else None

    def transcribe_progress(done: float, total: float, message: str) -> None:
        if progress and total:
            progress(5 + 80 * done / total, 100, f"{message} {done:.0f}/{total:.0f}s")

    try:
        transcript = _transcribe_video(
            video_path=active_video_path,
            output_dir=output_dir,
            model_size=model_size,
            language=language,
            initial_prompt=effective_prompt,
            beam_size=beam_size,
            progress_cb=transcribe_progress,
        )
        if transcript.get("warning"):
            warnings.append(transcript["warning"])

        scene_cuts: list[float] = []
        if scene_future is not None:
            if progress:
                progress(86, 100, "Detecting scene cuts")
            scene_cuts = scene_future.result()
    finally:
        scene_pool.shutdown(wait=False, cancel_futures=True)
    if detect_scenes:
        raw_data = json.loads(Path(transcript["transcript_json_path"]).read_text(encoding="utf-8"))
        transcript["readable_transcript"] = format_readable_transcript(
            raw_data.get("segments", []),
            scene_cuts=scene_cuts,
        )

    if progress:
        progress(93, 100, "Building keyframe contact sheet")
    keyframes = _extract_keyframes(
        video_path=active_video_path,
        output_dir=output_dir,
        max_frames=max_frames,
        scene_cuts=scene_cuts,
    )
    payload = _json(
        {
            "warnings": warnings,
            "active_video_path": active_video_path,
            "speech_clean": speech_clean_result,
            "metadata": meta,
            # A summary, not the whole profile: the glossary and fixes are applied for you and only cost tokens here.
            "brand_loaded": {
                "loaded_from": brand.loaded_from,
                "brand_name": brand.brand_name,
                "aspect": brand.aspect,
                "videos_dir": brand.videos_dir,
                "auto_clean_speech": brand.auto_clean_speech,
                "target_platforms": brand.target_platforms,
                "caption_fixes_count": len(brand.caption_fixes),
            },
            "scene_cut_count": len(scene_cuts),
            "scene_cuts": scene_cuts,
            "keyframes": keyframes,
            "transcript": transcript,
        },
    )
    if progress:
        progress(100, 100, "Analysis complete")
    return [
        TextContent(type="text", text=payload),
        _image_content(keyframes["contact_sheet_path"], keyframes.get("mime_type")),
    ]


@tool
def preview_rendered_clip(video_path: str, timestamp_sec: float = 2.0) -> list[TextContent | ImageContent]:
    """Extract a single preview frame from a rendered Short and return it as an image so the AI can visually verify layout & captions."""
    src = Path(video_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Video not found: {src}")

    with tempfile.TemporaryDirectory() as tmp:
        out_jpg = Path(tmp) / "preview.jpg"
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-ss",
                f"{max(0.0, float(timestamp_sec)):.2f}",
                "-i",
                str(src),
                "-frames:v",
                "1",
                "-vf",
                "scale=540:-2",
                "-q:v",
                "3",
                str(out_jpg),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 or not out_jpg.exists():
            raise RuntimeError(f"Could not extract preview frame:\n{proc.stderr[-1000:]}")
        img = _image_content(out_jpg, "image/jpeg")

    return [
        TextContent(type="text", text=_json({"video_path": str(src), "timestamp_sec": timestamp_sec})),
        img,
    ]


@tool
def download_video(
    url: str,
    output_dir: str | None = None,
    max_height: int = 1080,
    brand_json_path: str | None = None,
) -> str:
    """Download a video (e.g. YouTube URL) as MP4 for processing and return its path and metadata.

    Saves into `output_dir`, else brand.json `videos_dir`, else ~/Videos (so `list_videos` finds it).
    """
    brand = load_brand_profile(brand_json_path)
    target = output_dir or brand.videos_dir or str(default_videos_dir())
    return _json(_download_video(url=url, output_dir=target, max_height=max_height))


@tool
def inspect_video(video_path: str) -> str:
    """Inspect a local video file and return duration, resolution, fps, codecs, and audio availability."""
    return _json(_inspect_video(video_path))


@tool
def transcribe_video(
    video_path: str,
    output_dir: str | None = None,
    model_size: str = "auto",
    language: str | None = None,
    initial_prompt: str | None = None,
    brand_json_path: str | None = None,
    beam_size: int = 1,
    force: bool = False,
    ctx: Context | None = None,
) -> str:
    """Transcribe a video locally with faster-whisper (auto-loads brand.json initial_prompt if not passed).

    `model_size="auto"` picks large-v3-turbo on a working NVIDIA GPU and `small` on CPU.
    """
    brand = load_brand_profile(brand_json_path)
    effective_prompt = initial_prompt if initial_prompt is not None else (brand.initial_prompt or None)
    result = _transcribe_video(
        video_path=video_path,
        output_dir=output_dir,
        model_size=model_size,
        language=language,
        initial_prompt=effective_prompt,
        beam_size=beam_size,
        force=force,
        progress_cb=_progress_reporter(ctx),
    )
    return _json(result)


@tool
def extract_keyframes(
    video_path: str,
    output_dir: str | None = None,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    max_frames: int = 16,
    columns: int = 4,
    use_scene_cuts: bool = True,
) -> list[TextContent | ImageContent]:
    """Extract keyframes into a timestamp-labeled JPEG contact sheet and return it as an image.

    Use a narrow start_sec/end_sec window to check the framing of one proposed clip.
    With `use_scene_cuts`, frames are placed just after camera cuts in the window (labelled CUT).
    """
    cuts: list[float] | None = None
    if use_scene_cuts:
        cuts = _detect_scene_cuts(video_path)
    result = _extract_keyframes(
        video_path=video_path,
        output_dir=output_dir,
        start_sec=start_sec,
        end_sec=end_sec,
        max_frames=max_frames,
        columns=columns,
        scene_cuts=cuts,
    )
    return [
        TextContent(type="text", text=_json(result)),
        _image_content(result["contact_sheet_path"], result.get("mime_type")),
    ]


@tool
def detect_dead_air(
    video_path: str,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    noise_db: float = -32.0,
    min_silence_sec: float = 1.5,
) -> str:
    """Detect silent spans in a video. Check keyframes before trimming silent spans in physical demos."""
    result = _detect_dead_air(
        video_path=video_path,
        start_sec=start_sec,
        end_sec=end_sec,
        noise_db=noise_db,
        min_silence_sec=min_silence_sec,
    )
    return _json(result)


@tool
def render_step_shorts(
    video_path: str,
    steps: list[StepSpec],
    output_dir: str | None = None,
    transcript_json_path: str | None = None,
    brand_json_path: str | None = None,
    brand_name: str | None = None,
    logo_path: str | None = None,
    bg_color: str | None = None,
    accent_color: str | None = None,
    burn_subtitles: bool = True,
    normalize_audio: bool = True,
    caption_fixes: dict[str, str] | None = None,
    encoder: Literal["cpu", "nvenc", "auto"] = "cpu",
    max_workers: int | None = None,
    incremental: bool = True,
    aspect: str | None = None,
    end_card_text: str | None = None,
    show_step_total: bool | None = None,
    tighten_pauses_sec: float | None = None,
    target_platforms: list[str] | None = None,
    custom_max_sec: float | None = None,
    ctx: Context | None = None,
) -> str:
    """Batch-render short-form clips in parallel, auto-loading brand.json defaults and generating project.json, review.html, and timeline.fcpxml.

    Each item in `steps` accepts:
    - `step_number` (int)
    - `category`: 'step' (STEP N badge) or 'tip' (PRO TIP N badge)
    - `title` (str)
    - Either (`start`, `end`) OR `segments: [[s1, e1], [s2, e2]]` for jump cuts
      (a 3rd value fast-forwards that range, e.g. [312, 340, 4]; `fast_audio`: duck | mute | keep)
    - `framing`: branded_letterbox | blur_bg | crop_center | crop_left | crop_right | crop_custom (+ `crop_x_ratio`)
    - `zoom`: 1.0–3.0 (bigger picture; position with `crop_x_ratio`), `crop_keyframes`: [[source_sec, x_ratio], ...]
    - `callouts`: [{"at": source_sec, "duration": 3, "text": "40 mm cover"}]
    - `speed`: 0.5–3.0 (default 1.0)
    - `export_landscape`: optional bool (16:9 web clip)
    - `description`, `hashtags`: upload kit text (don't affect rendering)

    `target_platforms`: e.g. ["YouTube Shorts", "TikTok"] or ["Custom"] with `custom_max_sec`; the strictest
    limit is enforced (longer clips fail with a trim message, other clips still render).
    `aspect`: 9:16 (default) | 4:5 | 1:1 | 16:9. `tighten_pauses_sec` > 0 cuts silent pauses that long unless
    something is happening on screen. Brand.json supplies defaults for aspect, end card, step totals, hashtags
    and platform length limits. Every clip is checked after rendering (`qa_issues`).

    `encoder`: cpu (libx264) | nvenc (NVIDIA GPU) | auto (nvenc when it works here, else cpu).
    `max_workers`: clips rendered at once (default: chosen for this machine).

    Unknown step fields are rejected (so a misspelled name is reported instead of ignored), and a range
    that starts after the end of the video fails that clip with a clear message.
    A clip that fails is listed in `failed_clips` with its error; all other clips are still rendered.
    """
    brand = load_brand_profile(brand_json_path)
    merged_fixes = dict(brand.caption_fixes)
    if caption_fixes:
        merged_fixes.update(caption_fixes)

    result = _render_step_shorts(
        video_path=video_path,
        steps=steps,
        output_dir=output_dir,
        transcript_json_path=transcript_json_path,
        style={
            "brand_name": brand_name if brand_name is not None else brand.brand_name,
            "logo_path": logo_path if logo_path is not None else brand.logo_path,
            "bg_color": bg_color if bg_color is not None else brand.bg_color,
            "accent_color": accent_color if accent_color is not None else brand.accent_color,
            "burn_subtitles": burn_subtitles,
            "normalize_audio": normalize_audio,
            "caption_fixes": merged_fixes,
            "aspect": aspect or brand.aspect,
            "end_card_text": end_card_text if end_card_text is not None else brand.end_card_text,
            "show_step_total": show_step_total if show_step_total is not None else brand.show_step_total,
            "tighten_pauses_sec": tighten_pauses_sec if tighten_pauses_sec is not None else brand.tighten_pauses_sec,
            "default_hashtags": brand.default_hashtags,
            "duration_limits": brand.duration_limits if brand.duration_limits is not None else dict(DEFAULT_DURATION_LIMITS),
            "target_platforms": target_platforms if target_platforms is not None else brand.target_platforms,
            "custom_max_sec": custom_max_sec if custom_max_sec is not None else brand.custom_max_sec,
        },
        encoder=encoder,
        max_workers=max_workers,
        incremental=incremental,
        progress_cb=_progress_reporter(ctx),
    )
    return _json(result)


@tool
def render_project(
    project_json_path: str,
    incremental: bool = True,
    encoder: Literal["cpu", "nvenc", "auto"] | None = None,
    max_workers: int | None = None,
    ctx: Context | None = None,
) -> str:
    """Re-render an editable project.json manifest, skipping unchanged clips when incremental=True.

    `encoder` defaults to the one the project was last rendered with.
    """
    result = _render_project(
        project_json_path=project_json_path,
        incremental=incremental,
        encoder=encoder,
        max_workers=max_workers,
        progress_cb=_progress_reporter(ctx),
    )
    return _json(result)


@tool
def render_condensed(
    project_json_path: str,
    only_approved: bool = False,
    include_tips: bool = True,
    order: Literal["project", "source"] = "project",
    output_name: str | None = None,
) -> str:
    """Join a project's rendered clips into ONE condensed video with chapter markers (and a chapters .txt).

    For a condensed version of a long tutorial render the project with aspect '16:9' first; a 9:16 project
    gives a vertical "whole process in N minutes" edit. `order`: 'project' (clip order) or 'source' (timeline).
    Clips that changed since rendering, or failed, are listed in `skipped`.
    """
    res = _render_condensed(
        project_json_path,
        only_approved=only_approved,
        include_tips=include_tips,
        order=order,
        output_name=output_name,
    )
    return _json(res)


@tool
def check_setup(brand_json_path: str | None = None) -> str:
    """Diagnose the local setup: FFmpeg build (required filters, NVENC), Whisper device, brand.json, fonts."""
    from .layout import _FALLBACK_FONTS
    from .media import CAPTION_FONT_FILE, OPTIONAL_FILTERS, REQUIRED_FILTERS
    from .transcribe import AUTO_MODEL, _detect_device

    caps = ffmpeg_capabilities()
    problems: list[str] = []
    if not caps["ffmpeg"] or not caps["ffprobe"]:
        problems.append("FFmpeg/ffprobe not found on PATH")
    missing = [f for f in REQUIRED_FILTERS if caps["ffmpeg"] and f not in caps["filters"]]
    if missing:
        problems.append(f"FFmpeg lacks required filters: {', '.join(missing)} (install a full build)")
    missing_opt = [f for f in OPTIONAL_FILTERS if caps["ffmpeg"] and f not in caps["filters"]]
    device, compute = _detect_device()
    brand_info: dict[str, Any]
    try:
        brand = load_brand_profile(brand_json_path)
        brand_info = {"loaded_from": brand.loaded_from, "brand_name": brand.brand_name, "aspect": brand.aspect}
    except Exception as exc:  # report, don't fail the diagnosis
        brand_info = {"error": str(exc)}
        problems.append(f"brand.json: {exc}")
    return _json(
        {
            "ok": not problems,
            "problems": problems,
            "ffmpeg": {
                "path": caps["ffmpeg"],
                "version": caps["version"],
                "missing_optional_filters": missing_opt,
                "hdr_tone_mapping": not missing_opt,
                "nvenc": nvenc_available(),  # a real test encode, not just "this build lists h264_nvenc"
            },
            "transcription": {"device": device, "compute_type": compute, "auto_model": AUTO_MODEL.get(device)},
            "brand": brand_info,
            "fonts": {
                "caption_font": str(CAPTION_FONT_FILE) if CAPTION_FONT_FILE.is_file() else None,
                "fallback_fonts_found": [p for p, _ in _FALLBACK_FONTS if Path(p).is_file()],
            },
        },
    )


# ---------------------------------------------------------------- Review Studio process management


@tool
def launch_review_ui(
    project_json_path: str = "",
    port: int | None = None,
    open_browser: bool = True,
) -> str:
    """Open Step Shorts Studio in the browser — Studio Home, or straight into one project's Review Studio.

    The Studio is one local web app for all projects (started in the background if it isn't running):
    watch clips, edit cuts/titles/framing, approve, re-render, export, make a condensed edit, or start a
    new project from a video (transcribe + plan clips with the user's chosen AI model). Pass a
    project.json to open that project; leave it empty for Home. `port` defaults to the last one used (8765).
    Returns a sign-in URL that works once, for two minutes; after that the browser stays signed in.
    """
    from .hub import open_studio

    res = open_studio(project_json_path or None, port=port, open_browser=open_browser)
    return _json({**res, "project_json_path": project_json_path or None})


@tool
def stop_review_ui(project_json_path: str = "") -> str:
    """Stop Step Shorts Studio (all projects share one local Studio server)."""
    from .hub import stop_studio

    return _json({"stopped": stop_studio()})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
