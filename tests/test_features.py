"""Round-4 features: output shapes, hands-on footage tools, QA, upload kit, condensed edits, phone sources."""

from __future__ import annotations

import asyncio
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from step_shorts import media as media_mod
from step_shorts.layout import LAYOUTS, get_layout, layout_title, pick_title_font
from step_shorts.publish import youtube_chapters
from step_shorts.quality import check_clip, duration_warnings
from step_shorts.render import (
    RenderStyle,
    SourceInfo,
    StepSpec,
    _crop_ratio_expr,
    badge_totals,
    clip_fingerprint,
    is_full_bleed,
    map_to_output,
    render_condensed,
    render_step_shorts,
    tighten_pauses,
)
from step_shorts.subtitles import extract_words_for_segments, write_ass_subtitles

from .conftest import needs_ffmpeg, write_transcript


def _eval_expr(expr: str, t: float) -> float:
    """Evaluate the FFmpeg crop expression (if/lt/arithmetic only) at output time t."""
    py = expr.replace("if(", "_if(").replace("lt(", "_lt(")
    return float(eval(py, {"_if": lambda c, a, b: a if c else b, "_lt": lambda a, b: a < b, "t": t}))


def _probe(path: str | Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,duration,channels",
         "-show_chapters", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def _durations(path: str | Path) -> dict[str, float]:
    return {s["codec_type"]: float(s["duration"]) for s in _probe(path)["streams"]}


# ---------------------------------------------------------------- pure units


def test_every_aspect_has_a_sane_layout() -> None:
    assert get_layout(None) is LAYOUTS["9:16"] and get_layout("bogus") is LAYOUTS["9:16"]
    for name, lay in LAYOUTS.items():
        w, h = (int(x) for x in name.split(":"))
        assert abs(lay.W / lay.H - w / h) < 0.01, name
        assert lay.header_top >= lay.safe_top * 0.9  # header sits below the platform's top UI
        assert lay.caption_y < lay.H - lay.safe_bottom  # captions sit above the bottom UI
    assert LAYOUTS["16:9"].intro_only_header and not LAYOUTS["9:16"].intro_only_header


def test_crop_keyframes_start_at_crop_x_and_pan_into_each_keyframe() -> None:
    step = StepSpec(step_number=1, title="Pan", start=0.0, end=20.0, framing="crop_custom",
                    crop_x_ratio=0.3, crop_keyframes=[{"at": 10.0, "x": 0.7}])  # dict form is accepted too
    expr = _crop_ratio_expr(step, 0.3)
    assert _eval_expr(expr, 2.0) == pytest.approx(0.3)
    assert 0.3 < _eval_expr(expr, 9.7) < 0.7  # easing in
    assert _eval_expr(expr, 10.0) == pytest.approx(0.7)
    assert _eval_expr(expr, 19.0) == pytest.approx(0.7)


def test_crop_keyframes_switch_instantly_at_a_jump_cut() -> None:
    step = StepSpec(step_number=1, title="Cut", segments=[[0, 5], [30, 35]], framing="crop_custom",
                    crop_x_ratio=0.2, crop_keyframes=[[30.0, 0.8]])
    expr = _crop_ratio_expr(step, 0.2)
    assert _eval_expr(expr, 4.95) == pytest.approx(0.2)  # no pan bleeding into the previous shot
    assert _eval_expr(expr, 5.0) == pytest.approx(0.8)


def test_segment_speed_changes_duration_and_time_mapping() -> None:
    step = StepSpec(step_number=1, title="FF", segments=[[0, 10], [10, 30, 4], [40, 45]])
    assert step.output_duration() == pytest.approx(10 + 5 + 5)
    assert step.fast_mask() == [False, True, False]
    segs, speeds = step.resolved_segments(), step.segment_speeds()
    assert map_to_output(20.0, segs, speeds) == pytest.approx(12.5)
    assert map_to_output(42.0, segs, speeds) == pytest.approx(17.0)
    with pytest.raises(ValidationError):
        StepSpec(step_number=1, title="Bad", segments=[[0, 10, 20]])
    with pytest.raises(ValidationError):
        StepSpec(step_number=1, title="Bad", start=0, end=5, crop_keyframes=[[1, 1.5]])


def test_set_segments_keeps_speeds() -> None:
    step = StepSpec(step_number=1, title="Keep", segments=[[0, 10], [10, 30, 4]])
    step.set_segments([(0.1, 9.9), (10.0, 30.5)], [1.0, 4.0])
    assert step.segments == [(0.1, 9.9), (10.0, 30.5, 4.0)]


def test_badge_totals_per_category_and_never_wrong() -> None:
    style = RenderStyle(show_step_total=True)
    steps = [StepSpec(step_number=i, title=f"S{i}", start=i, end=i + 1) for i in (1, 2, 3)]
    steps.append(StepSpec(step_number=4, title="Tip", start=9, end=10, category="tip"))
    assert badge_totals(steps, style) == [3, 3, 3, None]  # "PRO TIP 4 OF 1" would be wrong
    assert badge_totals(steps, RenderStyle()) == [None] * 4


def test_fingerprint_tracks_badge_total_but_not_upload_text(tmp_path: Path) -> None:
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    style = RenderStyle()
    step = StepSpec(step_number=1, title="A", start=0, end=5)
    base = clip_fingerprint(src, step, style, "cpu", None)
    described = step.model_copy(update={"description": "Long text", "hashtags": ["diy"]})
    assert clip_fingerprint(src, described, style, "cpu", None) == base
    assert clip_fingerprint(src, step, style, "cpu", None, badge_total=3) != base
    limits = RenderStyle(duration_limits={"X": 10}, default_hashtags=["a"], qa_checks=False)
    assert clip_fingerprint(src, step, limits, "cpu", None) == base


def test_fast_segments_have_no_captions_and_later_words_shift(tmp_path: Path) -> None:
    words = [{"word": f"w{i}", "start": float(i), "end": i + 0.5} for i in range(30)]
    tr = tmp_path / "t.json"
    tr.write_text(json.dumps({"segments": [{"start": 0, "end": 30, "text": "", "words": words}]}), encoding="utf-8")
    out = extract_words_for_segments(tr, [(0, 5), (5, 25), (25, 30)], speeds=[1, 4, 1], skip=[False, True, False])
    texts = [w["word"] for w in out]
    assert "w10" not in texts and "w4" in texts and "w26" in texts
    w26 = next(w for w in out if w["word"] == "w26")
    assert w26["start"] == pytest.approx(5 + 5 + 1.0, abs=0.01)  # 5 s + 20 s/4 + 1 s


def test_ass_has_callouts_and_end_card(tmp_path: Path) -> None:
    ass = write_ass_subtitles(
        [{"word": "hello", "start": 0.0, "end": 0.5}], tmp_path / "c.ass",
        callouts=[(1.0, 3.0, "40 mm cover")], end_card=(8.0, 10.0, "Full build on the channel"),
    ).read_text(encoding="utf-8")
    assert "Style: Callout" in ass and "Style: EndCard" in ass
    assert re.search(r"Dialogue: 1,0:00:01\.00,0:00:03\.00,Callout.*40 mm cover", ass)
    assert re.search(r"Dialogue: 2,0:00:08\.00,0:00:10\.00,EndCard.*Full build on the channel", ass)


def test_youtube_chapter_rules() -> None:
    lines, warn = youtube_chapters([(30, "A"), (95, "B"), (100, "too close"), (200, "C")])
    assert lines[0].startswith("00:00 Intro")  # first chapter must be 00:00
    assert lines[1:] == ["00:30 A", "01:35 B", "03:20 C"] and warn is None
    lines, warn = youtube_chapters([(0, "Only"), (5, "Short")])
    assert lines == ["00:00 Only"] and warn


def test_duration_warnings_use_configured_limits() -> None:
    limits = {"YouTube Shorts": 180, "TikTok": 600, "Custom": 60}
    assert duration_warnings(59, limits) == []
    assert duration_warnings(200, limits) == ["Custom (60 s)", "YouTube Shorts (180 s)"]


def test_title_font_falls_back_and_reports_dropped_characters() -> None:
    path, _, text, dropped = pick_title_font("Fix it 🔥")
    assert "🔥" in dropped and "🔥" not in text and text.strip() == "Fix it"
    _, _, warning = layout_title("Fix it 🔥")
    assert warning and "🔥" in warning
    if sys.platform == "win32" and Path("C:/Windows/Fonts/msyhbd.ttc").is_file():
        path, _, text, dropped = pick_title_font("地基 Foundation")
        assert not dropped and "msyh" in path.lower()


def test_require_ffmpeg_names_missing_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe", "version": "n7-lite", "filters": frozenset({"scale"}), "encoders": frozenset()}
    monkeypatch.setattr(media_mod, "ffmpeg_capabilities", lambda: fake)
    with pytest.raises(RuntimeError, match="lacks the filter.*subtitles"):
        media_mod.require_ffmpeg(("subtitles",))
    monkeypatch.setattr(media_mod, "ffmpeg_capabilities", lambda: {**fake, "ffmpeg": None})
    with pytest.raises(RuntimeError, match="not found on PATH"):
        media_mod.require_ffmpeg()


def test_portrait_sources_fill_the_frame_and_hdr_is_flagged() -> None:
    portrait = SourceInfo.from_meta({"width": 1080, "height": 1920, "has_audio": True})
    landscape = SourceInfo.from_meta({"width": 1920, "height": 1080, "has_audio": True})
    step = StepSpec(step_number=1, title="P", start=0, end=5)
    assert is_full_bleed(step, RenderStyle(), portrait)
    assert not is_full_bleed(step, RenderStyle(), landscape)
    assert is_full_bleed(step, RenderStyle(aspect="16:9"), landscape)
    hdr = SourceInfo.from_meta({"width": 1920, "height": 1080, "is_hdr": True, "color_transfer": "arib-std-b67"})
    assert hdr.is_hdr and hdr.tonemap == (media_mod.has_filter("zscale") and media_mod.has_filter("tonemap"))


# ---------------------------------------------------------------- with FFmpeg


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


@needs_ffmpeg
@pytest.mark.parametrize("aspect,size", [("4:5", (1080, 1350)), ("1:1", (1080, 1080)), ("16:9", (1920, 1080))])
def test_output_shapes(tmp_path: Path, synthetic_video: Path, aspect: str, size: tuple[int, int]) -> None:
    out = render_step_shorts(
        synthetic_video, [{"step_number": 1, "title": "Shape", "start": 0.5, "end": 2.5}],
        output_dir=tmp_path, transcript_json_path=write_transcript(tmp_path / "t.json"), style={"aspect": aspect},
    )
    clip = out["clips"][0]
    assert clip["error"] is None and clip["aspect"] == aspect
    v = next(s for s in _probe(clip["short_path"])["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == size


@needs_ffmpeg
def test_fast_forward_segment_stays_in_sync_and_passes_qa(tmp_path: Path, synthetic_video: Path) -> None:
    out = render_step_shorts(
        synthetic_video,
        [{"step_number": 1, "title": "FF", "segments": [[0.0, 2.0], [2.0, 6.0, 4]], "fast_audio": "duck",
          "callouts": [{"at": 0.5, "text": "Speed 4x"}]}],
        output_dir=tmp_path, transcript_json_path=write_transcript(tmp_path / "t.json"),
        style={"snap_to_words": False, "end_card_text": "Bye", "show_step_total": True},
    )
    clip = out["clips"][0]
    d = _durations(clip["short_path"])
    assert d["video"] == pytest.approx(3.0, abs=0.05) and abs(d["audio"] - d["video"]) < 0.05
    assert clip["qa"]["ok"], clip["qa"]
    assert clip["qa"]["true_peak_dbtp"] <= -1.0


@needs_ffmpeg
def test_qa_flags_black_frames_and_quiet_audio(tmp_path: Path) -> None:
    clip = tmp_path / "bad.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=black:s=320x240:r=25:d=1.5", "-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=3",
            "-f", "lavfi", "-i", "sine=f=300:d=4.5", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v];[2:a]volume=0.02[a]",
            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip))
    qa = check_clip(clip, expected_sec=4.5)
    assert not qa["ok"]
    assert qa["black"] and qa["black"][0][0] == pytest.approx(0.0, abs=0.1)
    assert any("Loudness" in i or "LUFS" in i for i in qa["issues"]), qa["issues"]


@needs_ffmpeg
def test_rotated_phone_video_is_portrait(tmp_path: Path) -> None:
    flat = tmp_path / "flat.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(flat))
    rotated = tmp_path / "rotated.mp4"
    try:
        _ffmpeg("-display_rotation:v:0", "90", "-i", str(flat), "-c", "copy", str(rotated))
    except subprocess.CalledProcessError:
        pytest.skip("this FFmpeg can't write display rotation (-display_rotation needs FFmpeg 7+)")
    meta = media_mod.inspect_video(rotated)
    assert (meta["width"], meta["height"], meta["orientation"]) == (360, 640, "portrait")
    assert abs(meta["rotation"]) == 90


@needs_ffmpeg
def test_one_sided_mic_is_detected(tmp_path: Path) -> None:
    left = tmp_path / "left.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=3", "-f", "lavfi", "-i", "sine=f=300:d=3",
            "-filter_complex", "[1:a]pan=stereo|c0=c0|c1=0*c0[a]", "-map", "0:v", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(left))
    assert media_mod.detect_dead_channel(left, [(0.0, 3.0)]) == "left"
    out = render_step_shorts(left, [{"step_number": 1, "title": "Mono", "start": 0, "end": 2.5}], output_dir=tmp_path / "o",
                             style={"burn_subtitles": False})
    assert out["source_fixes"]["mono_from_channel"] == "left"
    assert any("one side" in w or "one-sided" in w or "channel" in w for w in out.get("warnings", []))


@needs_ffmpeg
def test_tighten_pauses_cuts_still_gaps_and_keeps_action(tmp_path: Path, synthetic_video: Path) -> None:
    words = [{"word": "before", "start": 0.2, "end": 0.6}, {"word": "after", "start": 4.0, "end": 4.4},
             {"word": "end", "start": 4.6, "end": 5.0}]
    tr = tmp_path / "t.json"
    tr.write_text(json.dumps({"segments": [{"start": 0.2, "end": 5.0, "text": "", "words": words}]}), encoding="utf-8")
    step = StepSpec(step_number=1, title="Gap", start=0.0, end=5.5)
    report = tighten_pauses(synthetic_video, tr, step, min_gap_sec=1.0, motion_threshold=1e9)  # nothing counts as action
    assert [r["action"] for r in report] == ["cut"]
    assert step.output_duration() < 5.5 - 2.5
    kept = StepSpec(step_number=1, title="Gap", start=0.0, end=5.5)
    report = tighten_pauses(synthetic_video, tr, kept, min_gap_sec=1.0, motion_threshold=0.0)  # everything is action
    assert [r["action"] for r in report] == ["kept (action on screen)"] and kept.output_duration() == pytest.approx(5.5)
    again = tighten_pauses(synthetic_video, tr, step, min_gap_sec=1.0, motion_threshold=1e9)
    assert not any(r["action"] == "cut" for r in again)  # idempotent


@needs_ffmpeg
def test_condensed_edit_upload_kit_and_studio(tmp_path: Path, synthetic_video: Path) -> None:
    from starlette.testclient import TestClient

    from step_shorts.review_server import create_review_app

    steps = [
        {"step_number": 1, "title": "One", "start": 0.0, "end": 1.5, "description": "First", "hashtags": ["grill"]},
        {"step_number": 2, "title": "Two", "start": 2.0, "end": 3.5},
        {"step_number": 3, "title": "Three", "start": 4.0, "end": 5.5, "status": "approved"},
    ]
    out = render_step_shorts(synthetic_video, steps, output_dir=tmp_path / "o",
                             transcript_json_path=write_transcript(tmp_path / "t.json"),
                             style={"snap_to_words": False, "default_hashtags": ["diy"]})
    with open(out["upload_kit"]["upload_kit_csv"], encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["title"] for r in rows] == ["One", "Two", "Three"]
    assert rows[0]["hashtags"] == "#grill #diy" and rows[0]["description"] == "First"

    cond = render_condensed(out["project_json_path"])
    assert cond["mode"] == "copy" and cond["clips_used"] == 3
    info = _probe(cond["path"])
    assert len(info["chapters"]) == 3
    assert _durations(cond["path"])["video"] == pytest.approx(4.5, abs=0.15)

    token = "t"
    client = TestClient(create_review_app(out["project_json_path"], token=token),
                        base_url="http://127.0.0.1:8765", headers={"X-Studio-Token": token})
    r = client.post("/api/condensed", json={"only_approved": True})
    assert r.status_code == 200 and r.json()["clips_used"] == 1, r.text
    exp = client.post("/api/export_ready").json()
    assert exp["count"] == 1 and Path(exp["upload_kit_csv"]).is_file()

    # Editing a clip after rendering makes it stale: the condensed edit skips it instead of using old footage.
    manifest = json.loads(Path(out["project_json_path"]).read_text(encoding="utf-8"))
    manifest["steps"][1]["end"] = 3.2
    Path(out["project_json_path"]).write_text(json.dumps(manifest), encoding="utf-8")
    cond = render_condensed(out["project_json_path"])
    assert cond["clips_used"] == 2 and "re-render" in cond["skipped"][0]["reason"]


@needs_ffmpeg
def test_check_setup_tool_reports_ffmpeg() -> None:
    from step_shorts.server import mcp

    res = asyncio.run(mcp.call_tool("check_setup", {}))
    data = json.loads(res.content[0].text)
    assert data["ffmpeg"]["path"] and "nvenc" in data["ffmpeg"]


# ---------------------------------------------------------------- enforced max length (target platforms)


def test_strictest_selected_platform_sets_the_max() -> None:
    from step_shorts.render import over_max_message

    style = RenderStyle(duration_limits={"YouTube Shorts": 180, "TikTok": 600, "Instagram Reels": 90},
                        target_platforms=["TikTok", "Instagram Reels"])
    assert style.max_duration() == (90.0, "Instagram Reels")
    assert over_max_message(89.9, style) is None and "90 s max" in over_max_message(95, style)
    custom = RenderStyle(target_platforms=["YouTube Shorts", "Custom"], custom_max_sec=45)
    assert custom.max_duration() == (45.0, "your custom limit")
    assert RenderStyle(target_platforms=["Custom"]).max_duration() is None  # custom with no limit
    assert RenderStyle().max_duration() is None
    with pytest.raises(ValidationError):
        RenderStyle(target_platforms=["MySpace"])


def test_platform_choice_does_not_rerender(tmp_path: Path) -> None:
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x")
    step = StepSpec(step_number=1, title="A", start=0, end=5)
    a = clip_fingerprint(src, step, RenderStyle(), "cpu", None)
    b = clip_fingerprint(src, step, RenderStyle(target_platforms=["Custom"], custom_max_sec=30), "cpu", None)
    assert a == b


@needs_ffmpeg
def test_clips_over_the_max_are_not_rendered_or_exported(tmp_path: Path, synthetic_video: Path) -> None:
    from starlette.testclient import TestClient

    from step_shorts.review_server import create_review_app

    steps = [
        {"step_number": 1, "title": "Short", "start": 0.0, "end": 1.5, "status": "approved"},
        {"step_number": 2, "title": "Long", "start": 0.0, "end": 5.5, "status": "approved"},
    ]
    out = render_step_shorts(synthetic_video, steps, output_dir=tmp_path / "o",
                             style={"snap_to_words": False, "burn_subtitles": False,
                                    "target_platforms": ["Custom"], "custom_max_sec": 5})
    short, long_ = out["clips"]
    assert short["error"] is None and Path(short["short_path"]).is_file()
    assert long_["too_long"] and "5 s max" in long_["error"] and not long_.get("short_path")
    assert out["clips_failed"] == 1

    client = TestClient(create_review_app(out["project_json_path"], token="t"),
                        base_url="http://127.0.0.1:8765", headers={"X-Studio-Token": "t"})
    exp = client.post("/api/export_ready").json()
    assert exp["count"] == 1 and exp["skipped_too_long"] == ["STEP 2: Long"]

    # Lowering the max after rendering also blocks export of a clip that is now too long (no re-render needed).
    view = client.get("/api/project").json()
    style = {**view["style"], "custom_max_sec": None, "target_platforms": ["Custom"]}
    client.post("/api/save", json={"steps": view["steps"], "style": style})
    render_step_shorts(synthetic_video, view["steps"], output_dir=tmp_path / "o",
                       style={**style, "snap_to_words": False, "burn_subtitles": False})
    assert client.post("/api/export_ready").json()["count"] == 2
    style["custom_max_sec"] = 5
    client.post("/api/save", json={"steps": client.get("/api/project").json()["steps"], "style": style})
    exp = client.post("/api/export_ready").json()
    assert exp["count"] == 1 and exp["skipped_too_long"] == ["STEP 2: Long"]
