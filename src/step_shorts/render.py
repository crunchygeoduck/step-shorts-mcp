"""FFmpeg + Pillow parallel batch renderer with editable project.json and incremental caching.

Renders short-form clips (9:16 Shorts/Reels/TikTok, 4:5 and 1:1 feed posts, 16:9 condensed/web edits)
from long tutorial, demo and how-to footage.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .layout import AspectMode, Layout, get_layout, layout_title, pick_title_font, _font
from .media import (
    CAPTION_FONT_FAMILY,
    CAPTION_FONT_FILE,
    Cancelled,
    default_render_workers,
    detect_dead_channel,
    format_timestamp,
    has_filter,
    inspect_video,
    load_font,
    motion_energy,
    require_ffmpeg,
    resolve_encoder,
    run_process,
)
from .publish import write_upload_kit
from .quality import check_clip, duration_warnings
from .review import write_review_html
from .subtitles import (
    extract_plain_text_for_segments,
    extract_words_for_segments,
    snap_segments_to_words,
    transcript_words,
    write_ass_subtitles,
)
from .timeline import write_fcpxml

# Bump whenever rendering output changes (filters, fonts, encoder flags) so incremental caches re-render.
RENDERER_VERSION = "5"

# Per-segment de-click fade length for jump cuts. Fades (unlike acrossfade) keep audio exactly as long
# as video, so lip sync never drifts no matter how many cuts a Short has.
JUMP_CUT_FADE_SEC = 0.015
# A segment at this speed or faster is "fast-forwarded action": no captions, audio ducked/muted.
FAST_SEGMENT_SPEED = 1.5
DUCK_VOLUME = 0.18  # ~-15 dB: keeps the sound of the work audible under a fast-forward
CROP_PAN_SEC = 0.6  # how long an animated crop takes to move to its next position
INTRO_HEADER_SEC = 4.0  # 16:9: title card length

FramingMode = Literal[
    "branded_letterbox",
    "blur_bg",
    "crop_center",
    "crop_left",
    "crop_right",
    "crop_custom",
]
EncoderMode = Literal["cpu", "nvenc"]
ProgressCallback = Callable[[float, float, str], None]

# Fields that never change the rendered pixels/audio, so editing them must not trigger a re-render.
NON_RENDER_STEP_FIELDS = {"status", "clip_id", "description", "hashtags"}
NON_RENDER_STYLE_FIELDS = {"duration_limits", "qa_checks", "default_hashtags", "target_platforms", "custom_max_sec"}

DEFAULT_DURATION_LIMITS: dict[str, float] = {
    # YouTube: official (support.google.com/youtube/answer/15424877). Others: common in-app limits —
    # platforms change these often, so override them in brand.json `duration_limits`.
    "YouTube Shorts": 180,
    "Instagram Reels": 180,
    "TikTok": 600,
}

CUSTOM_PLATFORM = "Custom"
# A range must start at least this long before the end of the source video to be renderable.
SEGMENT_END_MARGIN_SEC = 0.2

SegmentSpec = tuple[float, float] | tuple[float, float, float]


class Callout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: float = Field(..., ge=0.0, description="Source-video time (seconds) when the label appears")
    duration: float = Field(default=3.0, ge=0.5, le=15.0, description="Seconds on screen")
    text: str = Field(..., min_length=1, max_length=60, description="Short label, e.g. '40 mm rebar cover'")


class StepSpec(BaseModel):
    # Unknown keys are errors: a misspelled field (e.g. `crop_x`) must be reported, not silently dropped.
    model_config = ConfigDict(extra="forbid")

    clip_id: str | None = Field(
        default=None,
        description="Stable internal ID (auto-assigned). Links a step to its rendered files across edits/deletes.",
    )
    step_number: int = Field(..., ge=1, description="Step or tip number shown on the badge (e.g. 1, 2, 3)")
    category: Literal["step", "tip"] = Field(
        default="step",
        description="Badge category: 'step' for core process steps (STEP N) or 'tip' for bonus pro-tips/gotchas (PRO TIP N)",
    )
    title: str = Field(..., min_length=1, description="Short title (e.g. 'Light the Main Burner')")
    start: float | None = Field(default=None, ge=0.0, description="Start time in seconds (for single-range clips)")
    end: float | None = Field(default=None, gt=0.0, description="End time in seconds (for single-range clips)")
    segments: list[SegmentSpec] | None = Field(
        default=None,
        description=(
            "Ranges to stitch with jump cuts: [[start, end], ...]. Add a third value to fast-forward a range, "
            "e.g. [312.0, 340.0, 4] plays 28 s of digging in 7 s (captions off, sound ducked)"
        ),
    )
    framing: FramingMode = Field(
        default="branded_letterbox",
        description="Framing: branded_letterbox, blur_bg, crop_center, crop_left, crop_right, or crop_custom",
    )
    crop_x_ratio: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Horizontal position (0.0=far left, 0.5=center, 1.0=far right) for crop_custom and zoomed framings",
    )
    zoom: float = Field(
        default=1.0,
        ge=1.0,
        le=3.0,
        description=(
            "Show the picture bigger by trimming the sides (letterbox/blur) or zooming in (crop modes). "
            "1.33 ≈ 4:3, 1.78 ≈ square. Position with crop_x_ratio / crop_keyframes"
        ),
    )
    crop_keyframes: list[tuple[float, float]] | None = Field(
        default=None,
        description=(
            "Move the crop to follow the action: [[source_sec, x_ratio], ...] (read x_ratio off the contact-sheet "
            "ruler). The clip starts at crop_x_ratio, holds each position and pans smoothly (0.6 s) to arrive at the "
            "next keyframe; switches are instant at jump cuts"
        ),
    )
    callouts: list[Callout] = Field(
        default_factory=list,
        description="On-screen labels for key specs: [{'at': source_sec, 'duration': 3, 'text': '40 mm cover'}]",
    )
    speed: float = Field(default=1.0, ge=0.5, le=3.0, description="Playback speed multiplier for the whole clip")
    fast_audio: Literal["duck", "mute", "keep"] = Field(
        default="duck", description="Audio during fast-forwarded segments (speed >= 1.5): duck (quiet), mute, or keep"
    )
    export_landscape: bool = Field(
        default=False,
        description=(
            "Also export a clean 16:9 web clip (lossless stream-copy when a single 1.0x H.264 segment starts on a "
            "keyframe; otherwise a frame-accurate high-quality re-encode)"
        ),
    )
    status: Literal["review", "tweaking", "approved"] = Field(
        default="review",
        description="Review Studio pipeline status (does not affect video rendering cache)",
    )
    description: str = Field(default="", max_length=5000, description="Upload description for this clip (upload kit)")
    hashtags: list[str] = Field(default_factory=list, description="Upload hashtags for this clip (upload kit)")

    @field_validator("crop_keyframes", mode="before")
    @classmethod
    def _coerce_keyframes(cls, v: Any) -> Any:
        """Also accept [{'at': sec, 'x': ratio}, ...] and keep keyframes in time order."""
        if not v:
            return v
        out = []
        for kf in v:
            if isinstance(kf, dict):
                kf = (kf.get("at", kf.get("t")), kf.get("x", kf.get("x_ratio")))
            out.append(kf)
        try:
            return sorted(out, key=lambda k: float(k[0]))
        except (TypeError, ValueError, IndexError):
            return out

    @model_validator(mode="after")
    def _validate_ranges(self) -> "StepSpec":
        segs = self.resolved_segments()
        if not segs:
            raise ValueError(f"Step {self.step_number} must specify either (start, end) or segments.")
        for s, e in segs:
            if s < 0 or e <= s + 0.1:
                raise ValueError(f"Step {self.step_number} has invalid segment: [{s}, {e}]")
        for sp in self.own_segment_speeds():
            if not 0.25 <= sp <= 8.0:
                raise ValueError(f"Step {self.step_number}: segment speed {sp} must be between 0.25 and 8")
        for kf in self.crop_keyframes or []:
            if not 0.0 <= float(kf[1]) <= 1.0:
                raise ValueError(f"Step {self.step_number}: crop_keyframes x_ratio {kf[1]} must be 0.0-1.0")
        return self

    def resolved_segments(self) -> list[tuple[float, float]]:
        if self.segments:
            return [(float(s[0]), float(s[1])) for s in self.segments]
        if self.start is not None and self.end is not None:
            return [(float(self.start), float(self.end))]
        return []

    def own_segment_speeds(self) -> list[float]:
        """Per-segment fast-forward factors (third segment value, default 1.0)."""
        if self.segments:
            return [float(s[2]) if len(s) > 2 else 1.0 for s in self.segments]
        return [1.0] * len(self.resolved_segments())

    def segment_speeds(self) -> list[float]:
        """Effective playback speed of each segment (own speed x clip speed)."""
        return [sp * self.speed for sp in self.own_segment_speeds()]

    def fast_mask(self) -> list[bool]:
        return [sp >= FAST_SEGMENT_SPEED for sp in self.own_segment_speeds()]

    def output_duration(self) -> float:
        return sum((e - s) / sp for (s, e), sp in zip(self.resolved_segments(), self.segment_speeds()))

    def set_segments(self, pairs: list[tuple[float, float]], own_speeds: list[float] | None = None) -> None:
        """Replace the ranges, keeping per-segment speeds (snapping/pause trimming must not drop them)."""
        own = own_speeds or [1.0] * len(pairs)
        if len(pairs) == 1 and abs(own[0] - 1.0) < 1e-9 and not self.segments:
            self.start, self.end = pairs[0]
            return
        self.segments = [(s, e) if abs(sp - 1.0) < 1e-9 else (s, e, sp) for (s, e), sp in zip(pairs, own)]
        self.start = self.end = None


class RenderStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect: AspectMode = Field(
        default="9:16",
        description="Output shape: 9:16 (Shorts/Reels/TikTok), 4:5 or 1:1 (feed posts), 16:9 (condensed/web edits)",
    )
    brand_name: str = Field(default="", description="Optional business/brand name shown at top of clips")
    logo_path: str | None = Field(
        default=None,
        description="Optional path to a transparent PNG logo shown above the badge (replaces brand_name text)",
    )
    bg_color: str = Field(default="#0F172A", description="Canvas background hex for branded_letterbox")
    accent_color: str = Field(default="#F59E0B", description="Step badge, callout & highlight accent hex")
    burn_subtitles: bool = Field(default=True, description="Burn word-highlighted subtitles when transcript is provided")
    normalize_audio: bool = Field(
        default=True,
        description="Apply EBU R128 loudness normalization (-14 LUFS, YouTube/TikTok standard) to voice audio",
    )
    caption_fixes: dict[str, str] = Field(
        default_factory=dict,
        description="Case-insensitive word/phrase glossary fixes applied to subtitles before burning (e.g. {'Rio': 'Reo'})",
    )
    snap_to_words: bool = Field(
        default=True,
        description="Move clip/segment edges that cut through a spoken word to the nearest gap between words",
    )
    tighten_pauses_sec: float = Field(
        default=0.0,
        ge=0.0,
        le=10.0,
        description=(
            "Cut silent pauses at least this long (0 = off; try 1.2 for raw footage). Pauses where something is "
            "happening on screen (a demonstration) are kept"
        ),
    )
    tighten_motion_threshold: float = Field(
        default=2.5, ge=0.0, le=50.0, description="Motion level above which a silent pause counts as a demonstration"
    )
    show_step_total: bool = Field(default=False, description="Badge shows 'STEP 3 OF 11' instead of 'STEP 3'")
    end_card_text: str = Field(default="", max_length=60, description="Closing message box, e.g. 'Full build on our channel'")
    end_card_sec: float = Field(default=2.5, ge=1.0, le=6.0, description="How long the end card shows")
    duration_limits: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_DURATION_LIMITS),
        description="Warn when a clip is longer than these platform limits (seconds). Ignored for 16:9",
    )
    target_platforms: list[str] = Field(
        default_factory=list,
        description=(
            "Where the clips will be posted, e.g. ['YouTube Shorts', 'TikTok'] (names from duration_limits) and/or "
            "'Custom'. The strictest selected limit is ENFORCED: longer clips fail with a 'trim it' error and are "
            "never exported. Empty = no enforced limit (length warnings only)"
        ),
    )
    custom_max_sec: float | None = Field(
        default=None, ge=5.0, le=36000.0, description="Max length in seconds for 'Custom' (None = no limit)"
    )
    qa_checks: bool = Field(default=True, description="Check every rendered clip (loudness, black/frozen picture, A/V sync)")
    default_hashtags: list[str] = Field(default_factory=list, description="Hashtags added to every clip in the upload kit")

    @model_validator(mode="after")
    def _validate_platforms(self) -> "RenderStyle":
        unknown = [p for p in self.target_platforms if p != CUSTOM_PLATFORM and p not in self.duration_limits]
        if unknown:
            known = ", ".join([*self.duration_limits, CUSTOM_PLATFORM])
            raise ValueError(f"Unknown target platform(s) {', '.join(unknown)} (choose from {known})")
        self.target_platforms = list(dict.fromkeys(self.target_platforms))
        return self

    def selected_limits(self) -> dict[str, float]:
        """Length limits of the selected target platforms (custom limit included when set)."""
        out = {p: float(self.duration_limits[p]) for p in self.target_platforms if p in self.duration_limits}
        if CUSTOM_PLATFORM in self.target_platforms and self.custom_max_sec:
            out["your custom limit"] = float(self.custom_max_sec)
        return out

    def max_duration(self) -> tuple[float, str] | None:
        """The enforced max clip length and which platform sets it, or None when nothing is enforced."""
        limits = self.selected_limits()
        if not limits:
            return None
        name = min(limits, key=lambda k: limits[k])
        return limits[name], name


def over_max_message(duration: float, style: RenderStyle) -> str | None:
    """Readable reason a clip is too long for the selected platforms (None when it fits)."""
    mx = style.max_duration()
    if mx and duration > mx[0] + 0.05:  # tolerance for frame rounding
        return f"{duration:.1f} s is longer than the {mx[0]:g} s max ({mx[1]}) — trim it or change Target Platforms"
    return None


class ClipTooLongError(ValueError):
    """A clip is longer than the enforced max length for the selected platforms."""


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return fallback
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return fallback


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return slug[:48] or "step"


def step_base_name(step: StepSpec) -> str:
    """Output file stem for a step, e.g. 'step_03_fix_alignment' / 'tip_01_clean_rubble'."""
    prefix = "tip" if step.category == "tip" else "step"
    return f"{prefix}_{step.step_number:02d}_{_slugify(step.title)}"


def new_clip_id() -> str:
    return uuid.uuid4().hex[:12]


def _atempo_chain(speed: float) -> str:
    """Build valid FFmpeg atempo filter chain (each stage must be in [0.5, 2.0])."""
    factors: list[float] = []
    remaining = speed
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={f:.4f}" for f in factors)


def _file_signature(path: str | Path | None) -> list[Any] | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    st = p.stat()
    # File name (not full path) so moving a project + its video together doesn't invalidate every render.
    return [p.name, st.st_size, round(st.st_mtime, 2)]


def clip_fingerprint(
    src_path: Path,
    step: StepSpec,
    style: RenderStyle,
    encoder: EncoderMode,
    transcript_path: Path | None,
    badge_total: int | None = None,
) -> str:
    """Deterministic hash for incremental re-rendering.

    Excludes fields that never change the output (status, clip_id, upload text, QA/limit settings) so
    approving/reordering/describing never busts the cache, but includes the renderer version and the
    logo/font/source/transcript file signatures so code or asset changes do.
    """
    payload = {
        "renderer_version": RENDERER_VERSION,
        "src": _file_signature(src_path),
        "step": step.model_dump(exclude=NON_RENDER_STEP_FIELDS),
        "style": style.model_dump(exclude=NON_RENDER_STYLE_FIELDS),
        "logo": _file_signature(style.logo_path),
        "font": _file_signature(CAPTION_FONT_FILE),
        "encoder": encoder,
        "transcript": _file_signature(transcript_path),
    }
    if badge_total:  # "STEP 3 OF 11" changes the pixels
        payload["badge_total"] = badge_total
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def badge_totals(steps: list[StepSpec], style: RenderStyle) -> list[int | None]:
    """'OF N' total for each step's badge (count of steps in the same category), or None when off.

    Omitted when the numbering doesn't fit the count (e.g. a tip numbered 3 when there is one tip would
    read "PRO TIP 3 OF 1"), so the badge never states something wrong.
    """
    if not style.show_step_total:
        return [None] * len(steps)
    counts: dict[str, int] = {}
    for st in steps:
        counts[st.category] = counts.get(st.category, 0) + 1
    return [counts[st.category] if st.step_number <= counts[st.category] else None for st in steps]


@dataclass
class SourceInfo:
    """What the filters need to know about the source (display orientation, HDR, broken stereo)."""

    width: int = 1920
    height: int = 1080
    fps: str = "30"
    has_audio: bool = True
    sar_fix: bool = False
    is_hdr: bool = False
    tonemap: bool = False
    transfer: str | None = None
    primaries: str | None = None
    channel_fix: str | None = None  # "left"/"right": copy that channel to both ears
    video_codec: str | None = "h264"
    audio_codec: str | None = "aac"

    @classmethod
    def from_meta(cls, meta: dict[str, Any], channel_fix: str | None = None) -> "SourceInfo":
        is_hdr = bool(meta.get("is_hdr"))
        return cls(
            width=int(meta.get("width") or 1920),
            height=int(meta.get("height") or 1080),
            fps=output_fps(meta),
            has_audio=bool(meta.get("has_audio")),
            sar_fix=str(meta.get("sample_aspect_ratio") or "1:1") not in ("1:1", "0:1"),
            is_hdr=is_hdr,
            tonemap=is_hdr and has_filter("zscale") and has_filter("tonemap"),
            transfer=meta.get("color_transfer"),
            primaries=meta.get("color_primaries"),
            channel_fix=channel_fix,
            video_codec=meta.get("video_codec"),
            audio_codec=meta.get("audio_codec"),
        )


def output_fps(meta: dict[str, Any]) -> str:
    """Frame rate for renders: keep the source rate (capped at 60), default 30."""
    fps = meta.get("fps") or 0
    rational = meta.get("fps_rational")
    if not fps or fps <= 0:
        return "30"
    if fps > 60.5:
        return "60"
    return str(rational or round(fps, 3))


def _even(x: float) -> int:
    return max(2, int(round(x / 2.0)) * 2)


def map_to_output(t: float, segments: list[tuple[float, float]], speeds: list[float], clamp: bool = False) -> float | None:
    """Convert a source-video timestamp to clip (output) time. Outside every segment: None, or the
    nearest segment edge when `clamp`."""
    offset = 0.0
    best: tuple[float, float] | None = None  # (distance, output time)
    for (s, e), sp in zip(segments, speeds):
        if s <= t <= e:
            return offset + (t - s) / sp
        for edge_src, edge_out in ((s, offset), (e, offset + (e - s) / sp)):
            d = abs(t - edge_src)
            if best is None or d < best[0]:
                best = (d, edge_out)
        offset += (e - s) / sp
    return best[1] if clamp and best else None


def _segment_boundaries_out(segments: list[tuple[float, float]], speeds: list[float]) -> list[float]:
    out, offset = [], 0.0
    for (s, e), sp in zip(segments[:-1], speeds[:-1]):
        offset += (e - s) / sp
        out.append(offset)
    return out


def _crop_ratio_expr(step: StepSpec, base_ratio: float) -> str:
    """FFmpeg expression (in output time `t`) for the horizontal crop position 0..1.

    With crop_keyframes the frame holds each position, then eases (smoothstep) to the next one over
    CROP_PAN_SEC, arriving at the keyframe time; at a jump cut it switches instantly.
    """
    segs, speeds = step.resolved_segments(), step.segment_speeds()
    kfs: list[tuple[float, float]] = []
    for src_t, ratio in step.crop_keyframes or []:
        out_t = map_to_output(float(src_t), segs, speeds, clamp=True)
        if out_t is not None:
            kfs.append((round(out_t, 3), float(ratio)))
    kfs = sorted(dict(kfs).items())
    if not kfs:
        return f"{base_ratio:.4f}"
    if kfs[0][0] > 0.05:
        # crop_x_ratio is where the clip starts; the first keyframe is where it moves to.
        kfs.insert(0, (0.0, float(base_ratio)))
    if len(kfs) == 1:
        return f"{kfs[0][1]:.4f}"
    cuts = _segment_boundaries_out(segs, speeds)
    expr = f"{kfs[-1][1]:.4f}"
    for i in range(len(kfs) - 2, -1, -1):
        (t0, r0), (t1, r1) = kfs[i], kfs[i + 1]
        at_cut = any(abs(t1 - c) <= 0.3 for c in cuts)
        pan = 0.0 if at_cut else min(CROP_PAN_SEC, t1 - t0)
        if pan <= 0.0:
            seg_expr = f"{r0:.4f}"
            expr = f"if(lt(t,{t1:.3f}),{seg_expr},{expr})"
            continue
        p0 = t1 - pan
        u = f"((t-{p0:.3f})/{pan:.3f})"
        ease = f"({u}*{u}*(3-2*{u}))"
        expr = f"if(lt(t,{p0:.3f}),{r0:.4f},if(lt(t,{t1:.3f}),{r0:.4f}+({r1 - r0:.4f})*{ease},{expr}))"
    return expr


def _hdr_to_sdr_chain(src: SourceInfo) -> str:
    """HDR (HLG/PQ, e.g. iPhone) -> SDR BT.709 tone-mapping, so colours don't come out washed out."""
    tin = src.transfer or "arib-std-b67"
    pin = src.primaries or "bt2020"
    return (
        f"zscale=tin={tin}:pin={pin}:min=bt2020nc:t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
        "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
    )


_OUTPUT_COLOR_TAGS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def _badge_text(step: StepSpec, total: int | None) -> str:
    word = "PRO TIP" if step.category == "tip" else "STEP"
    return f"{word} {step.step_number} OF {total}" if total else f"{word} {step.step_number}"


def _create_header_overlay(
    output_png: Path,
    step: StepSpec,
    style: RenderStyle,
    full_bleed: bool,
    layout: Layout | None = None,
    badge_total: int | None = None,
) -> Path:
    """Transparent canvas-size PNG: optional logo/brand line, STEP/PRO TIP badge and wrapped title.

    Everything is placed inside the layout's safe zone (below the apps' top buttons).
    """
    lay = layout or get_layout(style.aspect)
    w, h = lay.W, lay.H
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    accent_rgb = _hex_to_rgb(style.accent_color, (245, 158, 11))

    if full_bleed or lay.intro_only_header:
        for y in range(lay.gradient_h):
            alpha = int(195 * (1.0 - y / float(lay.gradient_h)))
            draw.line([(0, y), (w, y)], fill=(10, 14, 22, alpha))

    top_y = lay.header_top
    if style.logo_path and Path(style.logo_path).exists():
        with Image.open(style.logo_path) as raw_logo:
            logo = raw_logo.convert("RGBA")
            logo.thumbnail((340, 72), Image.Resampling.LANCZOS)
            overlay.alpha_composite(logo, dest=((w - logo.width) // 2, top_y))
            top_y += logo.height + 24
    elif style.brand_name.strip():
        b_path, b_idx, b_text, _ = pick_title_font(style.brand_name.upper())
        brand_font = _font(b_path, b_idx, 30)
        bw = draw.textlength(b_text, font=brand_font)
        draw.text(((w - bw) // 2, top_y), b_text, fill=(203, 213, 225, 230), font=brand_font)
        top_y += 54

    badge_text = _badge_text(step, badge_total)
    badge_font = load_font(38, bold=True)
    tb = draw.textbbox((0, 0), badge_text, font=badge_font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    pad_x, pad_y = 34, 14
    pill_w, pill_h = tw + pad_x * 2, th + pad_y * 2
    pill_x0, pill_y0 = (w - pill_w) // 2, top_y
    draw.rounded_rectangle([pill_x0, pill_y0, pill_x0 + pill_w, pill_y0 + pill_h], radius=pill_h // 2, fill=(*accent_rgb, 255))
    draw.text((pill_x0 + pad_x - tb[0], pill_y0 + pad_y - tb[1]), badge_text, fill=(15, 23, 42, 255), font=badge_font)

    title_font, wrapped, _ = layout_title(step.title, lay)
    cur_y = pill_y0 + pill_h + 28
    for line in wrapped:
        lb = draw.textbbox((0, 0), line, font=title_font)
        lw, lh = lb[2] - lb[0], lb[3] - lb[1]
        tx = (w - lw) // 2
        draw.text((tx + 2, cur_y + 3), line, fill=(0, 0, 0, 175), font=title_font)
        draw.text((tx, cur_y), line, fill=(248, 250, 252, 255), font=title_font)
        cur_y += lh + 16

    overlay.save(output_png, format="PNG")
    return output_png


def is_full_bleed(step: StepSpec, style: RenderStyle, src: SourceInfo | None = None) -> bool:
    """True when the picture fills the whole canvas (crop modes, or a source already as tall as the canvas,
    e.g. vertical phone video in a 9:16 clip)."""
    if step.framing not in ("branded_letterbox", "blur_bg"):
        return True
    s = src or SourceInfo()
    lay = get_layout(style.aspect)
    fg_aspect = (s.width / step.zoom) / max(1, s.height)
    return fg_aspect <= (lay.W / lay.H) * 1.15


def _audio_chains(
    step: StepSpec,
    src: SourceInfo,
    normalize: bool,
    prefix: str,
) -> tuple[list[str], str]:
    """Per-segment audio pinned to its exact (sped-up) length + de-click fades, concat, loudness, ducking.

    Returns (filter parts, output label).
    """
    segments, speeds, fast = step.resolved_segments(), step.segment_speeds(), step.fast_mask()
    n = len(segments)
    parts: list[str] = []
    labels: list[str] = []
    for i, ((s, e), sp) in enumerate(zip(segments, speeds)):
        dur = e - s
        out_dur = dur / sp
        chain: list[str] = []
        if src.channel_fix:
            ch = "c0" if src.channel_fix == "left" else "c1"
            chain.append(f"pan=stereo|c0={ch}|c1={ch}")
        # Pin each piece to exactly its segment length so A/V sync can't drift across cuts.
        chain += ["asetpts=PTS-STARTPTS", f"atrim=end={dur:.3f}", f"apad=whole_dur={dur:.3f}"]
        if abs(sp - 1.0) > 1e-3:
            chain += [_atempo_chain(sp), f"apad=whole_dur={out_dur:.3f}", f"atrim=end={out_dur:.3f}"]
        if n > 1:
            fade = min(JUMP_CUT_FADE_SEC, out_dur / 4)
            chain += [f"afade=t=in:d={fade:.3f}", f"afade=t=out:st={out_dur - fade:.3f}:d={fade:.3f}"]
        parts.append(f"[{i}:a]{','.join(chain)}[{prefix}a{i}]")
        labels.append(f"[{prefix}a{i}]")
    parts.append(f"{''.join(labels)}concat=n={n}:v=0:a=1[{prefix}cata]")

    post: list[str] = []
    if normalize:
        # Resample BEFORE loudnorm: with 44.1 kHz sources, loudnorm on concatenated jump-cut audio drops
        # the tail (4.6s of audio came out as 3.2s on FFmpeg 8.1, and -shortest then cut the video too).
        # loudnorm's own true-peak limiter overshoots after AAC encoding (measured -0.8 dBTP on a -1.5 target);
        # a latency-compensated brick-wall limiter at ~-2 dBFS keeps uploads under -1 dBTP.
        post += ["aresample=48000", "loudnorm=I=-14:TP=-2:LRA=11", "alimiter=limit=0.79:attack=2:release=50:level=0:latency=1"]
    # Duck/mute fast-forwarded action AFTER loudnorm (loudnorm would otherwise turn it back up).
    if step.fast_audio != "keep" and any(fast):
        ranges, offset = [], 0.0
        for (s, e), sp, is_fast in zip(segments, speeds, fast):
            if is_fast:
                ranges.append(f"between(t,{offset:.3f},{offset + (e - s) / sp:.3f})")
            offset += (e - s) / sp
        vol = 0.0 if step.fast_audio == "mute" else DUCK_VOLUME
        post.append(f"volume=volume={vol}:enable='{'+'.join(ranges)}'")
    if post:
        parts.append(f"[{prefix}cata]{','.join(post)}[{prefix}aout]")
        return parts, f"[{prefix}aout]"
    return parts, f"[{prefix}cata]"


def _video_segments(step: StepSpec, src: SourceInfo, prefix: str) -> tuple[list[str], str]:
    """Per-segment video (timestamps reset, sped up), concatenated, with SAR/HDR fixes applied once."""
    segments, speeds = step.resolved_segments(), step.segment_speeds()
    parts: list[str] = []
    for i, sp in enumerate(speeds):
        pts = "setpts=PTS-STARTPTS" if abs(sp - 1.0) <= 1e-3 else f"setpts=(PTS-STARTPTS)/{sp:.4f}"
        parts.append(f"[{i}:v]{pts}[{prefix}v{i}]")
    n = len(segments)
    fixes: list[str] = []
    if src.sar_fix:  # anamorphic sources (e.g. HDV 1440x1080): make pixels square first
        fixes.append("scale=trunc(iw*sar/2)*2:ih,setsar=1")
    if src.is_hdr and src.tonemap:
        fixes.append(_hdr_to_sdr_chain(src))
    tail = f",{','.join(fixes)}" if fixes else ""
    parts.append(f"{''.join(f'[{prefix}v{i}]' for i in range(n))}concat=n={n}:v=1:a=0{tail}[{prefix}catv]")
    return parts, f"[{prefix}catv]"


def _build_vertical_filter(
    step: StepSpec,
    style: RenderStyle,
    has_subtitles: bool,
    segment_count: int | None = None,
    has_audio: bool = True,
    fps: str = "30",
    src: SourceInfo | None = None,
) -> tuple[str, str, str | None]:
    """Build the FFmpeg filter_complex graph for one clip on the style's canvas (9:16 / 4:5 / 1:1 / 16:9).

    Inputs 0..n-1: source video segments; input n: transparent header overlay PNG.
    Returns (filter_complex, video_map_label, audio_map_label_or_none).
    """
    s = src or SourceInfo(fps=fps, has_audio=has_audio)
    lay = get_layout(style.aspect)
    W, H = lay.W, lay.H
    n = len(step.resolved_segments())
    if segment_count is not None and segment_count != n:
        raise ValueError(f"segment_count {segment_count} does not match the step's {n} segments")
    overlay_idx = n
    bg_hex = style.bg_color.lstrip("#")
    if len(bg_hex) != 6 or any(c not in "0123456789abcdefABCDEF" for c in bg_hex):
        bg_hex = "0F172A"

    parts, cat_v = _video_segments(step, s, "")
    audio_map: str | None = None
    if has_audio and s.has_audio:
        a_parts, audio_map = _audio_chains(step, s, style.normalize_audio, "")
        parts += a_parts

    sw, sh = s.width, s.height
    canvas_aspect = W / H
    fixed = {"crop_left": 0.0, "crop_center": 0.5, "crop_right": 1.0}
    ratio = _crop_ratio_expr(step, fixed.get(step.framing, step.crop_x_ratio))

    if is_full_bleed(step, style, s):
        # Largest canvas-shaped window in the source, shrunk by zoom, moved horizontally by `ratio`.
        if sw / sh > canvas_aspect:
            win_w, win_h = sh * canvas_aspect, float(sh)
        else:
            win_w, win_h = float(sw), sw / canvas_aspect
        win_w, win_h = _even(min(sw, win_w / step.zoom)), _even(min(sh, win_h / step.zoom))
        dx, dy = sw - win_w, (sh - win_h) // 2
        base = (
            f"{cat_v}crop=w={win_w}:h={win_h}:x='{dx}*({ratio})':y={dy},"
            f"scale={W}:{H},setsar=1[comp];"
        )
    else:
        # Fit: full height, sides trimmed by zoom, scaled to canvas width, placed in the video area.
        cw = _even(min(sw, sw / step.zoom))
        fg_h = _even(W * sh / cw)
        y0 = int(min(max(0, lay.video_center_y - fg_h // 2), H - fg_h))
        trim = f"crop=w={cw}:h={sh}:x='{sw - cw}*({ratio})':y=0," if cw < sw else ""
        if step.framing == "branded_letterbox":
            # pad (not a color source + overlay): no extra input to fall out of step with, so no lost frame.
            base = f"{cat_v}{trim}scale={W}:{fg_h},setsar=1,pad={W}:{H}:0:{y0}:color=0x{bg_hex}[comp];"
        else:
            base = (
                f"{cat_v}split=2[vbg][vfg];"
                f"[vbg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=28,eq=brightness=-0.12,setsar=1[bg];"
                f"[vfg]{trim}scale={W}:{fg_h},setsar=1[fg];"
                f"[bg][fg]overlay=0:{y0}[comp];"
            )

    if lay.intro_only_header:
        fade_st = INTRO_HEADER_SEC - 0.5
        base += (
            f"[{overlay_idx}:v]format=rgba,fade=t=out:st={fade_st:.2f}:d=0.5:alpha=1[hdr];"
            f"[comp][hdr]overlay=0:0:eof_action=pass[titled]"
        )
    else:
        base += f"[comp][{overlay_idx}:v]overlay=0:0[titled]"

    # Relative paths only (cwd=tmp_dir): avoids Windows drive-letter escaping bugs in libass.
    # fps= on every framing mode: caps high-frame-rate sources at 60 and evens out speed-changed timing.
    tail = (
        f"[titled]fps={s.fps if src else fps}:eof_action=pass,subtitles=captions.ass:fontsdir=fonts[vout]"
        if has_subtitles
        else f"[titled]fps={s.fps if src else fps}:eof_action=pass[vout]"
    )
    full_graph = ";".join([*parts, base, tail])
    return full_graph, "[vout]", audio_map


def _keyframe_at(src_path: Path, t: float, tolerance: float = 0.05) -> bool:
    """True if the source video has a keyframe within `tolerance` seconds of `t` (stream copy is exact)."""
    proc = run_process(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-skip_frame",
            "nokey",
            "-read_intervals",
            f"{max(0.0, t - 5.0):.3f}%{t + 1.0:.3f}",
            "-show_entries",
            "frame=best_effort_timestamp_time",
            "-of",
            "csv=p=0",
            str(src_path),
        ]
    )
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        try:
            if abs(float(line.strip().rstrip(",")) - t) <= tolerance:
                return True
        except ValueError:
            continue
    return False


def _run_ffmpeg_atomic(
    cmd: list[str], final_path: Path, cwd: Path | None, label: str, cancel: threading.Event | None = None
) -> None:
    """Run FFmpeg writing to a hidden partial file, then atomically replace `final_path`.

    A failed/cancelled/timed-out render never leaves a truncated MP4 that the cache would mistake for a
    good one. Setting `cancel` stops FFmpeg right away (raises `Cancelled`).
    """
    partial = final_path.with_name(f".{final_path.stem}.partial{final_path.suffix}")
    try:
        proc = run_process([*cmd, str(partial)], cwd=cwd, cancel=cancel)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if proc.returncode != 0 or not partial.exists():
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"{label}:\n{proc.stderr[-2000:]}")
    os.replace(partial, final_path)


# Codecs every browser/phone plays, so a stream-copied web clip is safe to put on a website.
_WEB_SAFE_VIDEO = {"h264"}
_WEB_SAFE_AUDIO = {None, "aac", "mp3"}


def _render_landscape(
    src_path: Path,
    has_audio: bool,
    step: StepSpec,
    segments: list[tuple[float, float]],
    landscape_out: Path,
    codecs: tuple[str | None, str | None] = ("h264", "aac"),
    src: SourceInfo | None = None,
    cancel: threading.Event | None = None,
) -> str:
    """Export the clean 16:9 web clip. Returns the mode used: 'copy' (lossless) or 'reencode'.

    Stream copy only for a single 1.0x segment that starts on a keyframe from a web-safe (H.264/AAC), SDR,
    normal-stereo source. AV1/VP9/HEVC (typical YouTube downloads), HDR and one-sided-mic sources are
    re-encoded (H.264, BT.709) so the clip plays everywhere and sounds right.
    """
    s = src or SourceInfo(has_audio=has_audio, video_codec=codecs[0], audio_codec=codecs[1])
    plain = (
        len(segments) == 1
        and all(abs(sp - 1.0) <= 1e-3 for sp in step.segment_speeds())
        and codecs[0] in _WEB_SAFE_VIDEO
        and codecs[1] in _WEB_SAFE_AUDIO
        and not s.is_hdr
        and not s.channel_fix
        and not s.sar_fix
    )
    if plain and _keyframe_at(src_path, segments[0][0]):
        s0, e0 = segments[0]
        l_cmd = [
            "ffmpeg", "-y", "-ss", f"{s0:.3f}", "-t", f"{e0 - s0:.3f}", "-i", str(src_path),
            "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart",
        ]
        _run_ffmpeg_atomic(l_cmd, landscape_out, None, f"Landscape export failed on step {step.step_number}", cancel)
        return "copy"

    # Stream copy from a non-keyframe start shows frozen/extra frames, so re-encode at high quality.
    l_cmd = ["ffmpeg", "-y"]
    for seg_start, seg_end in segments:
        l_cmd += ["-ss", f"{seg_start:.3f}", "-t", f"{seg_end - seg_start:.3f}", "-i", str(src_path)]
    parts, v_label = _video_segments(step, s, "l")
    parts.append(f"{v_label}fps={s.fps}:eof_action=pass[lvout]")
    maps = ["-map", "[lvout]"]
    if has_audio and s.has_audio:
        a_parts, a_label = _audio_chains(step, s, normalize=False, prefix="l")
        parts += a_parts
        maps += ["-map", a_label, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        maps += ["-an"]
    l_cmd += ["-filter_complex", ";".join(parts), *maps]
    l_cmd += [
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        *_OUTPUT_COLOR_TAGS, "-movflags", "+faststart",
    ]
    _run_ffmpeg_atomic(l_cmd, landscape_out, None, f"Landscape export failed on step {step.step_number}", cancel)
    return "reencode"


def _callout_events(step: StepSpec, out_dur: float) -> list[tuple[float, float, str]]:
    segs, speeds = step.resolved_segments(), step.segment_speeds()
    events: list[tuple[float, float, str]] = []
    for c in step.callouts:
        start = map_to_output(c.at, segs, speeds)
        if start is None:
            continue  # label time isn't inside the clip
        events.append((start, min(out_dur, start + c.duration), c.text))
    return events


def _render_single_step(
    src_path: Path,
    has_audio: bool,
    step: StepSpec,
    out_dir: Path,
    transcript_path: Path | None,
    style: RenderStyle,
    encoder: EncoderMode,
    prev_records: dict[str, dict[str, Any]],
    incremental: bool,
    fps: str = "30",
    codecs: tuple[str | None, str | None] = ("h264", "aac"),
    src: SourceInfo | None = None,
    badge_total: int | None = None,
    cancel: threading.Event | None = None,
) -> tuple[dict[str, Any], str]:
    """Render (or skip if unchanged) one clip (single or multi-segment jump-cut) + optional 16:9 web clip."""
    s = src or SourceInfo(fps=fps, has_audio=has_audio, video_codec=codecs[0], audio_codec=codecs[1])
    lay = get_layout(style.aspect)
    segments = step.resolved_segments()
    speeds = step.segment_speeds()
    out_dur = step.output_duration()
    if out_dur <= 0.1:
        raise ValueError(f"Step {step.step_number} has invalid segments: {segments}")

    base_name = step_base_name(step)
    short_out = out_dir / f"{base_name}_short.mp4"
    landscape_out = out_dir / f"{base_name}_web16x9.mp4" if step.export_landscape else None
    clip_hash = clip_fingerprint(src_path, step, style, encoder, transcript_path, badge_total)
    prev = prev_records.get(base_name) or {}

    can_skip = (
        incremental
        and prev.get("clip_hash") == clip_hash
        and short_out.exists()
        and short_out.stat().st_size > 0
        and (landscape_out is None or (landscape_out.exists() and landscape_out.stat().st_size > 0))
    )

    has_subs = False
    landscape_mode: str | None = prev.get("landscape_mode") if can_skip else None
    qa: dict[str, Any] | None = prev.get("qa") if can_skip else None
    if can_skip:
        has_subs = bool(prev.get("subtitles_burned", style.burn_subtitles and transcript_path))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            overlay_png = tmp_dir / "overlay.png"
            full_bleed = is_full_bleed(step, style, s)
            _create_header_overlay(overlay_png, step, style, full_bleed=full_bleed, layout=lay, badge_total=badge_total)

            words: list[dict[str, Any]] = []
            if style.burn_subtitles and transcript_path:
                words = extract_words_for_segments(
                    transcript_path,
                    segments,
                    caption_fixes=style.caption_fixes,
                    speeds=speeds,
                    skip=step.fast_mask(),  # no captions over fast-forwarded action
                )
            callouts = _callout_events(step, out_dur)
            end_card = None
            if style.end_card_text.strip() and out_dur > style.end_card_sec + 1.0:
                end_card = (out_dur - style.end_card_sec, out_dur, style.end_card_text)
            if words or callouts or end_card:
                font_name = "Segoe UI"
                fonts_dir = tmp_dir / "fonts"
                fonts_dir.mkdir()
                if CAPTION_FONT_FILE.is_file():
                    shutil.copy2(CAPTION_FONT_FILE, fonts_dir / CAPTION_FONT_FILE.name)
                    font_name = CAPTION_FONT_FAMILY
                caption_y = lay.caption_y
                write_ass_subtitles(
                    words,
                    tmp_dir / "captions.ass",
                    play_res_x=lay.W,
                    play_res_y=lay.H,
                    top_y=caption_y,
                    font_size=lay.caption_font,
                    max_chars_per_line=lay.caption_chars,
                    highlight_hex=style.accent_color,
                    font_name=font_name,
                    callouts=callouts,
                    callout_y=lay.callout_y,
                    end_card=end_card,
                    end_card_y=lay.end_card_y,
                )
                has_subs = bool(words)
            has_ass = bool(words or callouts or end_card)

            filter_complex, v_map, a_map = _build_vertical_filter(
                step, style, has_subtitles=has_ass, has_audio=has_audio, fps=s.fps, src=s
            )

            cmd = ["ffmpeg", "-y"]
            for seg_start, seg_end in segments:
                cmd += ["-ss", f"{seg_start:.3f}", "-t", f"{seg_end - seg_start:.3f}", "-i", str(src_path)]
            header_len = min(out_dur, INTRO_HEADER_SEC) if lay.intro_only_header else out_dur
            cmd += ["-loop", "1", "-t", f"{header_len:.3f}", "-i", str(overlay_png),
                    "-filter_complex", filter_complex, "-map", v_map]
            if a_map:
                cmd += ["-map", a_map, "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2"]
            else:
                cmd += ["-an"]
            if encoder == "nvenc":
                cmd += ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"]
            else:
                cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
            cmd += ["-pix_fmt", "yuv420p", *_OUTPUT_COLOR_TAGS, "-movflags", "+faststart", "-shortest"]
            _run_ffmpeg_atomic(cmd, short_out, tmp_dir, f"FFmpeg failed on step {step.step_number}", cancel)

            if landscape_out is not None:
                landscape_mode = _render_landscape(src_path, has_audio, step, segments, landscape_out, codecs, s, cancel)

        if style.qa_checks:
            qa = check_clip(short_out, expected_sec=out_dur, has_audio=bool(a_map), normalized=style.normalize_audio)

    excerpt = (
        extract_plain_text_for_segments(transcript_path, segments, caption_fixes=style.caption_fixes)
        if transcript_path
        else ""
    )

    _, _, title_warning = layout_title(step.title, lay)
    if style.target_platforms:
        over = duration_warnings(out_dur, style.selected_limits())
    else:
        over = [] if style.aspect == "16:9" else duration_warnings(out_dur, style.duration_limits)
    clip_record = {
        "clip_id": step.clip_id,
        "step_number": step.step_number,
        "category": step.category,
        "title": step.title,
        "segments": [list(seg) for seg in (step.segments or [(step.start, step.end)])],
        "aspect": style.aspect,
        "output_duration_sec": round(out_dur, 2),
        "framing": step.framing,
        "encoder": encoder,
        "subtitles_burned": has_subs,
        "cached_skip": can_skip,
        "clip_hash": clip_hash,
        "base_name": base_name,
        "short_path": str(short_out),
        "landscape_path": str(landscape_out) if landscape_out else None,
        "landscape_mode": landscape_mode,
        "title_warning": title_warning,
        "over_limits": over,
        "qa": qa,
        "error": None,
    }
    return clip_record, excerpt


def _failed_record(step: StepSpec, out_dir: Path, encoder: EncoderMode, exc: BaseException) -> dict[str, Any]:
    base_name = step_base_name(step)
    short_out = out_dir / f"{base_name}_short.mp4"
    return {
        "clip_id": step.clip_id,
        "step_number": step.step_number,
        "category": step.category,
        "title": step.title,
        "segments": [list(seg) for seg in (step.segments or [(step.start, step.end)])],
        "aspect": None,
        "output_duration_sec": round(step.output_duration(), 2),
        "framing": step.framing,
        "encoder": encoder,
        "subtitles_burned": False,
        "cached_skip": False,
        "clip_hash": None,  # never cached: the next render retries this clip
        "base_name": base_name,
        "short_path": str(short_out) if short_out.exists() else None,
        "landscape_path": None,
        "landscape_mode": None,
        "title_warning": None,
        "over_limits": [],
        "qa": None,
        "too_long": isinstance(exc, ClipTooLongError),
        "error": str(exc) if isinstance(exc, ClipTooLongError) else f"{type(exc).__name__}: {exc}",
    }


def check_unique_base_names(steps: list[StepSpec]) -> None:
    """Two clips with the same badge + number + title would write the same files concurrently."""
    seen: dict[str, int] = {}
    dupes: list[str] = []
    for idx, step in enumerate(steps):
        name = step_base_name(step)
        if name in seen:
            dupes.append(f"clips #{seen[name] + 1} and #{idx + 1} both map to '{name}'")
        else:
            seen[name] = idx
    if dupes:
        raise ValueError(
            "Duplicate clip output names (change the step number, badge, or title): " + "; ".join(dupes)
        )


_OUTPUT_FILE_RE = re.compile(r".+_(short|web16x9)\.mp4$")
LOCK_FILENAME = ".render.lock"


class RenderLock:
    """Exclusive per-output-folder lock, held across processes (MCP server, Review Studio, CLI).

    Uses an OS file lock, so it is released automatically if the holding process dies.
    """

    def __init__(self, out_dir: Path) -> None:
        self.path = out_dir / LOCK_FILENAME
        self._fh: Any = None

    def __enter__(self) -> "RenderLock":
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            fh.close()
            raise RuntimeError(
                f"Another render is already running for {self.path.parent} (Review Studio, CLI or another "
                "Claude chat). Wait for it to finish, then try again."
            ) from exc
        self._fh = fh
        return self

    def __exit__(self, *exc: Any) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def find_transcript_for(video_path: str | Path) -> Path | None:
    """Newest transcript_*.json in the video's default work folder whose recorded source matches this video."""
    src = Path(video_path).expanduser().resolve()
    work = src.parent / f"{src.stem}_work"
    if not work.is_dir():
        return None
    size = src.stat().st_size if src.exists() else None
    candidates = sorted(work.glob("transcript_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for cand in candidates:
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("source_size") not in (None, size):
            continue
        if data.get("segments"):
            return cand
    return None


def _relpath(path: Path | None, base: Path) -> str | None:
    if path is None:
        return None
    try:
        return os.path.relpath(path, base)
    except ValueError:  # different drive on Windows
        return None


def resolve_project_paths(manifest: dict[str, Any], project_json_path: str | Path) -> tuple[Path, Path | None]:
    """Locate the source video and transcript of a project, even if the folders were moved together.

    Tries the stored absolute path first, then the path relative to project.json, then (transcript only)
    the newest matching transcript next to the video.
    """
    base = Path(project_json_path).expanduser().resolve().parent

    def pick(abs_key: str, rel_key: str) -> Path | None:
        cands = []
        if manifest.get(abs_key):
            cands.append(Path(manifest[abs_key]))
        if manifest.get(rel_key):
            cands.append((base / manifest[rel_key]).resolve())
        for c in cands:
            if c.exists():
                return c
        return cands[0] if cands else None

    video = pick("video_path", "video_path_rel")
    if video is None:
        raise ValueError("project.json has no video_path")
    transcript = pick("transcript_json_path", "transcript_json_path_rel")
    if transcript is not None and not transcript.exists():
        transcript = None
    return video, transcript


def _remove_orphaned_outputs(
    prev_manifest: dict[str, Any], keep_names: set[str], out_dir: Path
) -> list[str]:
    """Delete renders from the previous manifest that no clip produces any more (renamed/deleted clips,
    16:9 export switched off). Only files the previous project.json pointed to inside out_dir are touched."""
    removed: list[str] = []
    for rec in prev_manifest.get("rendered_clips", []) or []:
        for key in ("short_path", "landscape_path"):
            raw = rec.get(key)
            if not raw:
                continue
            f = out_dir / Path(raw).name
            if f.name in keep_names or not _OUTPUT_FILE_RE.match(f.name) or not f.is_file():
                continue
            try:
                f.unlink()
                removed.append(f.name)
            except OSError:
                pass
    return sorted(set(removed))


PAUSE_KEEP_AFTER_SEC = 0.25  # breathing room kept after the last word before a cut pause
PAUSE_KEEP_BEFORE_SEC = 0.15  # ...and before the next word


def tighten_pauses(
    src_path: Path,
    transcript_path: Path,
    step: StepSpec,
    min_gap_sec: float,
    motion_threshold: float,
) -> list[dict[str, Any]]:
    """Cut silent pauses >= min_gap_sec inside the step's segments, unless something is happening on
    screen (motion above the threshold = a silent demonstration, which is kept). Edits `step` in place and
    returns what was cut. Idempotent: what's left of a cut pause is shorter than min_gap_sec.
    """
    min_gap = max(0.8, float(min_gap_sec))
    words = transcript_words(transcript_path)
    new_pairs: list[tuple[float, float]] = []
    new_speeds: list[float] = []
    report: list[dict[str, Any]] = []
    for (s, e), own in zip(step.resolved_segments(), step.own_segment_speeds()):
        if own >= FAST_SEGMENT_SPEED:  # already fast-forwarded: leave alone
            new_pairs.append((s, e))
            new_speeds.append(own)
            continue
        inside = [w for w in words if s <= (float(w["start"]) + float(w["end"])) / 2 < e]
        cursor = s
        for a, b in zip(inside, inside[1:]):
            gap_start, gap_end = float(a["end"]), float(b["start"])
            if gap_end - gap_start < min_gap:
                continue
            cut_a, cut_b = gap_start + PAUSE_KEEP_AFTER_SEC, gap_end - PAUSE_KEEP_BEFORE_SEC
            if cut_b - cut_a < 0.5:
                continue
            motion = motion_energy(src_path, cut_a, cut_b)
            entry = {"step_number": step.step_number, "title": step.title, "from": round(cut_a, 2),
                     "to": round(cut_b, 2), "seconds": round(cut_b - cut_a, 2), "motion": motion}
            if motion >= motion_threshold:
                report.append({**entry, "action": "kept (action on screen)"})
                continue
            if cut_a - cursor >= 0.3:
                new_pairs.append((round(cursor, 2), round(cut_a, 2)))
                new_speeds.append(own)
            cursor = cut_b
            report.append({**entry, "action": "cut"})
        if e - cursor >= 0.3:
            new_pairs.append((round(cursor, 2), e))
            new_speeds.append(own)
    if any(r["action"] == "cut" for r in report) and new_pairs:
        step.set_segments(new_pairs, new_speeds)
    return report


def render_step_shorts(
    video_path: str | Path,
    steps: list[dict[str, Any] | StepSpec],
    output_dir: str | Path | None = None,
    transcript_json_path: str | Path | None = None,
    style: dict[str, Any] | RenderStyle | None = None,
    encoder: EncoderMode | Literal["auto"] = "cpu",
    max_workers: int | None = None,
    incremental: bool = True,
    progress_cb: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """Batch-render clips in parallel and persist an editable project.json manifest.

    `encoder="auto"` uses NVENC when the GPU encoder really works, else libx264. `max_workers=None` picks a
    sensible number of parallel clips for the encoder and CPU. Setting `cancel` stops the running FFmpeg
    processes and raises `Cancelled`.

    A failing clip does not abort the batch: it is reported in `failed_clips` (and in its manifest record's
    `error`), every other clip is still rendered, and project.json is always written.

    If `transcript_json_path` is omitted, the newest transcript in `<video>_work/` is used (reported in
    `warnings`). Clip edges that cut through a spoken word are moved into the nearest gap (`snapped_edges`),
    and with `tighten_pauses_sec` dead-air pauses are cut (`tightened_pauses`).
    """
    require_ffmpeg(("subtitles", "loudnorm"))
    src_path = Path(video_path).expanduser().resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Video not found: {src_path}")

    meta = inspect_video(src_path)
    has_audio = bool(meta["has_audio"])
    warnings: list[str] = []
    encoder = resolve_encoder(encoder)  # type: ignore[assignment]

    parsed_steps = [s if isinstance(s, StepSpec) else StepSpec(**s) for s in steps]
    for step in parsed_steps:
        if not step.clip_id:
            step.clip_id = new_clip_id()
    check_unique_base_names(parsed_steps)

    # A range that runs a little past the end of the video is trimmed to it (one that starts past the end
    # fails that clip with a readable message in _render_batch).
    source_sec = float(meta.get("duration_sec") or 0.0)
    if source_sec > 0:
        for step in parsed_steps:
            segs = step.resolved_segments()
            fixed = [(s, min(e, source_sec)) if s < source_sec - SEGMENT_END_MARGIN_SEC else (s, e) for s, e in segs]
            if fixed != segs:
                step.set_segments(fixed, step.own_segment_speeds())
            if any(e > source_sec + 0.5 for _, e in segs):
                warnings.append(
                    f"{step_base_name(step)}: a range ran past the end of the video ({source_sec:g} s) and was trimmed to it."
                )
    parsed_style = style if isinstance(style, RenderStyle) else RenderStyle(**(style or {}))

    out_dir = Path(output_dir).expanduser().resolve() if output_dir else src_path.parent / f"{src_path.stem}_shorts"
    out_dir.mkdir(parents=True, exist_ok=True)

    transcript_path = Path(transcript_json_path).expanduser().resolve() if transcript_json_path else None
    if transcript_path and not transcript_path.exists():
        warnings.append(f"Transcript not found: {transcript_path} — rendering without captions.")
        transcript_path = None
    elif transcript_path is None:
        transcript_path = find_transcript_for(src_path)
        if transcript_path:
            warnings.append(f"No transcript_json_path given; using {transcript_path.name} found next to the video.")
        elif parsed_style.burn_subtitles:
            warnings.append(
                "No transcript found (run transcribe_video/analyze_video first or pass transcript_json_path) — "
                "clips were rendered WITHOUT captions."
            )

    # Source fixes, detected once per batch.
    channel_fix = None
    if has_audio and int(meta.get("audio_channels") or 0) == 2:
        windows = [seg for st in parsed_steps[:3] for seg in st.resolved_segments()[:1]]
        channel_fix = detect_dead_channel(src_path, windows)
        if channel_fix:
            warnings.append(
                f"Voice is only on the {channel_fix} audio channel (one-sided mic) — copied to both ears."
            )
    src = SourceInfo.from_meta(meta, channel_fix)
    if src.is_hdr and not src.tonemap:
        warnings.append("HDR source but this FFmpeg lacks zscale/tonemap — colours may look washed out. Install a full FFmpeg build.")
    source_fixes = {
        "orientation": meta.get("orientation"),
        "rotation": meta.get("rotation"),
        "hdr_tone_mapped": src.is_hdr and src.tonemap,
        "mono_from_channel": channel_fix,
        "square_pixels_fixed": src.sar_fix,
    }

    snapped: list[dict[str, Any]] = []
    tightened: list[dict[str, Any]] = []
    if transcript_path:
        for step in parsed_steps:
            if parsed_style.snap_to_words:
                new_segs, changes = snap_segments_to_words(transcript_path, step.resolved_segments())
                if changes:
                    step.set_segments(new_segs, step.own_segment_speeds())
                    snapped += [{"step_number": step.step_number, "title": step.title, **ch} for ch in changes]
            if parsed_style.tighten_pauses_sec > 0:
                tightened += tighten_pauses(
                    src_path, transcript_path, step, parsed_style.tighten_pauses_sec,
                    parsed_style.tighten_motion_threshold,
                )

    with RenderLock(out_dir):
        result = _render_batch(
            src_path, meta, src, parsed_steps, parsed_style, out_dir,
            transcript_path, encoder, max_workers, incremental, progress_cb, cancel,
        )
    result["snapped_edges"] = snapped
    result["tightened_pauses"] = tightened
    result["source_fixes"] = source_fixes
    result["warnings"] = warnings + result.pop("_clip_warnings")
    return result


def _render_batch(
    src_path: Path,
    meta: dict[str, Any],
    src: SourceInfo,
    parsed_steps: list[StepSpec],
    parsed_style: RenderStyle,
    out_dir: Path,
    transcript_path: Path | None,
    encoder: EncoderMode,
    max_workers: int | None,
    incremental: bool,
    progress_cb: ProgressCallback | None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    project_path = out_dir / "project.json"
    prev_records: dict[str, dict[str, Any]] = {}
    prev_manifest: dict[str, Any] = {}
    if project_path.exists():
        try:
            prev_manifest = json.loads(project_path.read_text(encoding="utf-8"))
            if incremental:
                for prev_clip in prev_manifest.get("rendered_clips", []):
                    if prev_clip.get("base_name") and prev_clip.get("clip_hash"):
                        prev_records[prev_clip["base_name"]] = prev_clip
        except Exception:
            prev_records = {}
            prev_manifest = {}

    total = len(parsed_steps)
    done = 0
    if progress_cb:
        progress_cb(0, total, f"Rendering {total} clips")
    totals = badge_totals(parsed_steps, parsed_style)
    codecs = (src.video_codec, src.audio_codec)

    source_sec = float(meta.get("duration_sec") or 0.0)

    def _render(idx: int, step: StepSpec) -> tuple[dict[str, Any], str]:
        try:
            if source_sec > 0:
                for s, e in step.resolved_segments():
                    if s >= source_sec - SEGMENT_END_MARGIN_SEC:
                        raise ValueError(
                            f"Range [{s:g}, {e:g}] starts at or after the end of the video "
                            f"({source_sec:g} s long) — fix this clip's times."
                        )
            too_long = over_max_message(step.output_duration(), parsed_style)
            if too_long:
                raise ClipTooLongError(too_long)
            return _render_single_step(
                src_path, src.has_audio, step, out_dir, transcript_path, parsed_style, encoder, prev_records,
                incremental, src.fps, codecs, src, totals[idx], cancel,
            )
        except Cancelled:
            raise  # the whole batch was cancelled: not a per-clip failure
        except Exception as exc:  # isolate per-clip failures
            return _failed_record(step, out_dir, encoder, exc), ""

    workers = max(1, min(int(max_workers or default_render_workers(encoder)), len(parsed_steps) or 1))
    results: list[tuple[dict[str, Any], str] | None] = [None] * total
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_to_idx = {pool.submit(_render, idx, step): idx for idx, step in enumerate(parsed_steps)}
        try:
            for fut in as_completed(future_to_idx):
                idx = future_to_idx[fut]
                results[idx] = fut.result()
                done += 1
                if progress_cb:
                    rec = results[idx][0]  # type: ignore[index]
                    verb = "failed" if rec["error"] else ("unchanged" if rec["cached_skip"] else "rendered")
                    progress_cb(done, total, f"{rec['base_name']} {verb} ({done}/{total})")
        except BaseException:  # progress_cb raised to cancel: don't start the clips still waiting
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    rendered = [r[0] for r in results if r is not None]
    excerpts = [r[1] for r in results if r is not None]

    keep_names: set[str] = set()
    for step in parsed_steps:
        keep_names.add(f"{step_base_name(step)}_short.mp4")
        if step.export_landscape:
            keep_names.add(f"{step_base_name(step)}_web16x9.mp4")
    removed_files = _remove_orphaned_outputs(prev_manifest, keep_names, out_dir)

    summary_lines = [
        f"# Clips: {src_path.name}",
        "",
        f"Source duration: `{meta['duration_formatted']}` ({meta['width']}x{meta['height']}) · output {parsed_style.aspect}",
        "",
    ]
    for step, clip, excerpt in zip(parsed_steps, rendered, excerpts):
        segs = step.resolved_segments()
        range_str = " + ".join(
            f"`{format_timestamp(s)}` → `{format_timestamp(e)}`" + (f" ({sp:g}x)" if abs(sp - 1) > 1e-3 else "")
            for (s, e), sp in zip(segs, step.own_segment_speeds())
        )
        heading_label = "Pro Tip" if step.category == "tip" else "Step"
        summary_lines.append(f"## {heading_label} {step.step_number}: {step.title}")
        summary_lines.append(f"- **Source range:** {range_str} (speed `{step.speed}x`, framing `{step.framing}`)")
        if clip["error"]:
            summary_lines.append(f"- **RENDER FAILED:** {clip['error'].splitlines()[0]}")
        else:
            summary_lines.append(f"- **File:** `{Path(clip['short_path']).name}` ({clip['output_duration_sec']} s)")
        if clip.get("over_limits"):
            summary_lines.append(f"- **Too long for:** {', '.join(clip['over_limits'])}")
        if clip.get("qa") and clip["qa"].get("issues"):
            summary_lines.append(f"- **Check:** {'; '.join(clip['qa']['issues'])}")
        if clip["landscape_path"]:
            summary_lines.append(
                f"- **16:9 Web clip:** `{Path(clip['landscape_path']).name}` ({clip.get('landscape_mode')})"
            )
        if excerpt:
            summary_lines.append(f"- **Transcript:** {excerpt}")
        summary_lines.append("")

    summary_path = out_dir / "steps_summary.md"
    summary_path.write_text("\n".join(summary_lines), encoding="utf-8")

    review_path = write_review_html(
        out_dir,
        source_filename=src_path.name,
        clips=rendered,
        excerpts=excerpts,
        brand_name=parsed_style.brand_name,
    )
    fcpxml_path = write_fcpxml(
        src_path=src_path,
        meta=meta,
        steps=parsed_steps,
        output_fcpxml_path=out_dir / "timeline.fcpxml",
    )
    step_dicts = [s.model_dump() for s in parsed_steps]
    kit = write_upload_kit(
        out_dir, step_dicts, rendered, default_hashtags=parsed_style.default_hashtags,
        source_duration=meta.get("duration_sec"),
    )

    # Keep any extra top-level keys other tools stored in project.json.
    manifest = {k: v for k, v in prev_manifest.items() if k not in {"rendered_clips"}}
    manifest.update(
        {
            "video_path": str(src_path),
            "video_path_rel": _relpath(src_path, out_dir),
            "source_duration_sec": meta.get("duration_sec"),
            "transcript_json_path": str(transcript_path) if transcript_path else None,
            "transcript_json_path_rel": _relpath(transcript_path, out_dir),
            "output_dir": str(out_dir),
            "encoder": encoder,
            "max_workers": max_workers,  # None = pick automatically for this machine
            "renderer_version": RENDERER_VERSION,
            "style": parsed_style.model_dump(),
            "steps": step_dicts,
            "rendered_clips": rendered,
        }
    )
    tmp_manifest = project_path.with_suffix(".json.partial")
    tmp_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_manifest, project_path)

    clip_warnings: list[str] = []
    for c in rendered:
        if c.get("title_warning"):
            clip_warnings.append(f"{c['base_name']}: {c['title_warning']}")
        if c.get("over_limits"):
            clip_warnings.append(
                f"{c['base_name']} is {c['output_duration_sec']} s — longer than {', '.join(c['over_limits'])}"
            )
    if kit.get("chapters_warning"):
        clip_warnings.append(f"youtube_chapters.txt: {kit['chapters_warning']}")

    skipped_count = sum(1 for c in rendered if c["cached_skip"])
    failed = [
        {"base_name": c["base_name"], "step_number": c["step_number"], "title": c["title"], "error": c["error"]}
        for c in rendered
        if c["error"]
    ]
    qa_issues = [
        {"base_name": c["base_name"], "issues": c["qa"]["issues"], "notes": c["qa"].get("notes", [])}
        for c in rendered
        if c.get("qa") and (c["qa"].get("issues") or c["qa"].get("notes"))
    ]
    return {
        "ok": not failed,
        "output_dir": str(out_dir),
        "project_json_path": str(project_path),
        "summary_path": str(summary_path),
        "review_html_path": str(review_path),
        "timeline_fcpxml_path": str(fcpxml_path),
        "upload_kit": kit,
        "transcript_json_path": str(transcript_path) if transcript_path else None,
        "aspect": parsed_style.aspect,
        "clips_total": len(rendered),
        "clips_rendered": len(rendered) - skipped_count - len(failed),
        "clips_skipped_unchanged": skipped_count,
        "clips_failed": len(failed),
        "failed_clips": failed,
        "qa_issues": qa_issues,
        "removed_files": removed_files,
        "clips": rendered,
        "_clip_warnings": clip_warnings,
    }


def render_project(
    project_json_path: str | Path,
    incremental: bool = True,
    encoder: EncoderMode | Literal["auto"] | None = None,
    max_workers: int | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
) -> dict[str, Any]:
    """Re-render an editable project.json manifest (skipping unchanged clips when incremental=True).

    Renders into the folder that contains project.json, so a project folder can be moved or copied.
    """
    proj_path = Path(project_json_path).expanduser().resolve()
    if not proj_path.exists():
        raise FileNotFoundError(f"Project manifest not found: {proj_path}")

    manifest = json.loads(proj_path.read_text(encoding="utf-8"))
    video, transcript = resolve_project_paths(manifest, proj_path)
    return render_step_shorts(
        video_path=video,
        steps=manifest["steps"],
        output_dir=proj_path.parent,
        transcript_json_path=transcript,
        style=manifest.get("style"),
        encoder=encoder or manifest.get("encoder", "cpu"),
        max_workers=max_workers if max_workers is not None else manifest.get("max_workers"),
        incremental=incremental,
        progress_cb=progress_cb,
        cancel=cancel,
    )


def render_condensed(
    project_json_path: str | Path,
    only_approved: bool = False,
    include_tips: bool = True,
    order: Literal["project", "source"] = "project",
    output_name: str | None = None,
) -> dict[str, Any]:
    """Join a project's rendered clips into one condensed video with chapter markers.

    Use a 16:9 project (style.aspect='16:9') for a condensed version of a long tutorial, or a 9:16 one for a
    "full process in 3 minutes" vertical edit. Only up-to-date, successfully rendered clips are used;
    the rest are listed in `skipped`. Writes condensed_chapters.txt (YouTube description format) too.
    """
    from .publish import clip_label, concat_clips

    proj = Path(project_json_path).expanduser().resolve()
    if not proj.exists():
        raise FileNotFoundError(f"Project manifest not found: {proj}")
    manifest = json.loads(proj.read_text(encoding="utf-8"))
    video, transcript = resolve_project_paths(manifest, proj)
    style = RenderStyle(**(manifest.get("style") or {}))
    steps = [StepSpec(**s) for s in manifest.get("steps", [])]
    encoder = manifest.get("encoder", "cpu")
    totals = badge_totals(steps, style)
    by_id = {r["clip_id"]: r for r in manifest.get("rendered_clips", []) if r.get("clip_id")}

    picked: list[tuple[StepSpec, Path]] = []
    skipped: list[dict[str, str]] = []
    for idx, step in enumerate(steps):
        label = clip_label(step.model_dump())
        if only_approved and step.status != "approved":
            continue
        if not include_tips and step.category == "tip":
            continue
        rec = by_id.get(step.clip_id or "")
        f = proj.parent / Path(rec["short_path"]).name if rec and rec.get("short_path") else None
        if not rec or rec.get("error") or f is None or not f.is_file():
            skipped.append({"clip": label, "reason": "not rendered (or the last render failed)"})
            continue
        if video.exists() and clip_fingerprint(video, step, style, encoder, transcript, totals[idx]) != rec.get("clip_hash"):
            skipped.append({"clip": label, "reason": "changed since it was rendered — re-render first"})
            continue
        picked.append((step, f))
    if order == "source":
        picked.sort(key=lambda item: item[0].resolved_segments()[0][0])
    if not picked:
        raise ValueError("No up-to-date rendered clips to join" + (" (approve some clips first)" if only_approved else "") + ".")

    name = output_name or ("condensed_approved.mp4" if only_approved else "condensed.mp4")
    if not name.lower().endswith(".mp4"):
        name += ".mp4"
    out_path = proj.parent / Path(name).name
    with RenderLock(proj.parent):
        res = concat_clips([f for _, f in picked], [clip_label(st.model_dump()) for st, _ in picked], out_path)
    chapters_path = proj.parent / f"{out_path.stem}_chapters.txt"
    chapters_path.write_text("\n".join(res["youtube_chapters"]) + "\n", encoding="utf-8")
    return {
        **res,
        "aspect": style.aspect,
        "clips_used": len(picked),
        "skipped": skipped,
        "chapters_path": str(chapters_path),
    }
