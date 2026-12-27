"""FCPXML 1.9 timeline exporter for DaVinci Resolve, Final Cut Pro, and Adobe Premiere."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import quote


def _to_frames(seconds: float, fps_num: int, fps_den: int) -> int:
    return max(0, int(round(seconds * fps_num / fps_den)))


def _frames_to_time(frames: int, fps_num: int, fps_den: int) -> str:
    """Exact frame-aligned rational time (e.g. '1500/30s')."""
    return f"{frames * fps_den}/{fps_num}s"


def _to_fcpx_time(seconds: float, fps_num: int, fps_den: int) -> str:
    """Quantize seconds to exact frame-aligned rational time (e.g. '1500/30s')."""
    return _frames_to_time(_to_frames(seconds, fps_num, fps_den), fps_num, fps_den)


def _format_name(height: int, fps_num: int, fps_den: int) -> str:
    rate = fps_num / fps_den
    label = f"{rate:.2f}".replace(".", "").rstrip("0") if fps_den != 1 else str(fps_num)
    # FCP names drop-frame-style rates as 2398 / 2997 / 5994.
    if fps_den == 1001:
        label = {24000: "2398", 30000: "2997", 60000: "5994"}.get(fps_num, label)
    return f"FFVideoFormat{height}p{label}"


def _file_uri(path: Path) -> str:
    posix = path.resolve().as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    return "file://" + quote(posix, safe="/:")


def write_fcpxml(
    src_path: Path,
    meta: dict[str, Any],
    steps: list[Any],
    output_fcpxml_path: Path,
    project_name: str | None = None,
) -> Path:
    """Export an FCPXML 1.9 timeline containing all step segments with named chapter markers."""
    fps = float(meta.get("fps") or 30.0)
    # Use clean rational frame durations for common rates (24, 25, 29.97, 30, 50, 59.94, 60)
    if abs(fps - 29.97) < 0.05:
        fps_num, fps_den = 30000, 1001
    elif abs(fps - 59.94) < 0.05:
        fps_num, fps_den = 60000, 1001
    elif abs(fps - 23.976) < 0.05:
        fps_num, fps_den = 24000, 1001
    else:
        frac = Fraction(round(fps)).limit_denominator(1000)
        fps_num, fps_den = frac.numerator, frac.denominator

    width = int(meta.get("width") or 1920)
    height = int(meta.get("height") or 1080)
    src_dur = float(meta.get("duration_sec") or 0.0)
    has_audio = bool(meta.get("has_audio", True))

    fcpxml = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(fcpxml, "resources")
    ET.SubElement(
        resources,
        "format",
        id="r1",
        name=_format_name(height, fps_num, fps_den),
        frameDuration=f"{fps_den}/{fps_num}s",
        width=str(width),
        height=str(height),
    )
    asset = ET.SubElement(
        resources,
        "asset",
        id="r2",
        name=src_path.stem,
        start="0s",
        duration=_to_fcpx_time(src_dur, fps_num, fps_den),
        hasVideo="1",
        hasAudio="1" if has_audio else "0",
        format="r1",
    )
    ET.SubElement(asset, "media-rep", kind="original-media", src=_file_uri(src_path))

    library = ET.SubElement(fcpxml, "library")
    event = ET.SubElement(library, "event", name="Step Shorts Rough Cut")
    proj = ET.SubElement(event, "project", name=project_name or f"{src_path.stem} - Steps")

    # Quantize every segment to whole frames FIRST, then accumulate integer frames, so each clip's
    # offset is exactly the previous clip's offset + duration (no 1-frame gaps/overlaps from rounding).
    planned: list[tuple[Any, int, int, int, int]] = []  # (step, seg_idx, seg_count, start_f, dur_f)
    for step in steps:
        segs = step.resolved_segments()
        for seg_idx, (seg_start, seg_end) in enumerate(segs):
            start_f = _to_frames(seg_start, fps_num, fps_den)
            dur_f = max(1, _to_frames(seg_end, fps_num, fps_den) - start_f)
            planned.append((step, seg_idx, len(segs), start_f, dur_f))

    total_frames = sum(p[4] for p in planned)
    seq = ET.SubElement(
        proj,
        "sequence",
        format="r1",
        duration=_frames_to_time(total_frames, fps_num, fps_den),
        tcStart="0s",
        tcFormat="NDF",
    )
    spine = ET.SubElement(seq, "spine")

    offset_f = 0
    for step, seg_idx, seg_count, start_f, dur_f in planned:
        label_prefix = "PRO TIP" if getattr(step, "category", "step") == "tip" else "STEP"
        clip_label = f"{label_prefix} {step.step_number}: {step.title}"
        ac = ET.SubElement(
            spine,
            "asset-clip",
            ref="r2",
            offset=_frames_to_time(offset_f, fps_num, fps_den),
            name=clip_label if seg_count == 1 else f"{clip_label} (Part {seg_idx + 1})",
            start=_frames_to_time(start_f, fps_num, fps_den),
            duration=_frames_to_time(dur_f, fps_num, fps_den),
            tcFormat="NDF",
        )
        if seg_idx == 0:
            ET.SubElement(
                ac,
                "marker",
                start=_frames_to_time(start_f, fps_num, fps_den),
                duration=f"{fps_den}/{fps_num}s",
                value=clip_label,
            )
        offset_f += dur_f

    ET.indent(fcpxml, space="  ")
    tree = ET.ElementTree(fcpxml)
    tree.write(output_fcpxml_path, encoding="utf-8", xml_declaration=True)
    return output_fcpxml_path
