"""Fast unit tests (no FFmpeg needed unless marked)."""

from __future__ import annotations

import asyncio
import json
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import pytest

from step_shorts import brand as brand_mod
from step_shorts.media import choose_keyframe_times
from step_shorts.render import (
    RenderStyle,
    StepSpec,
    _build_vertical_filter,
    check_unique_base_names,
    clip_fingerprint,
    output_fps,
)
from step_shorts.subtitles import extract_words_for_window, write_ass_subtitles
from step_shorts.timeline import write_fcpxml
from step_shorts.transcribe import format_readable_transcript, resolve_model_size


def test_readable_transcript_keeps_mid_speech_cuts() -> None:
    text = format_readable_transcript(
        [
            {"start": 0.0, "end": 10.0, "text": "Long explanation while the camera changes."},
            {"start": 13.5, "end": 15.0, "text": "Next step."},
        ],
        scene_cuts=[4.0, 13.2],
    )
    lines = text.splitlines()
    assert "SCENE CUT (mid-speech) @ 00:04.00" in lines[1]
    assert "SCENE CUT + PAUSE 3.5s @ 00:13.20" in lines[2]


def test_choose_keyframe_times_prefers_cuts_and_fills_gaps() -> None:
    picks = choose_keyframe_times(0.0, 600.0, 8, scene_cuts=[100.0, 101.0, 300.0])
    assert len(picks) == 8
    cut_times = [t for t, is_cut in picks if is_cut]
    assert cut_times == [101.0, 102.0, 301.0]
    assert [t for t, _ in picks] == sorted(t for t, _ in picks)


def test_choose_keyframe_times_without_cuts_is_even() -> None:
    picks = choose_keyframe_times(0.0, 80.0, 4)
    assert [t for t, _ in picks] == [10.0, 30.0, 50.0, 70.0]


def test_jump_cuts_use_fades_not_acrossfade() -> None:
    step = StepSpec(step_number=1, title="x", segments=[[0, 2], [3, 5], [6, 9]])
    graph, _, amap = _build_vertical_filter(step, RenderStyle(), has_subtitles=True, segment_count=3, fps="60")
    assert "acrossfade" not in graph
    assert graph.count("afade=t=in") == 3 and "apad=whole_dur=3.000" in graph
    assert "concat=n=3:v=0:a=1" in graph and "fps=60" in graph
    assert "fontsdir=fonts" in graph and amap == "[aout]"


def test_output_fps_keeps_source_rate() -> None:
    assert output_fps({"fps": 29.97, "fps_rational": "30000/1001"}) == "30000/1001"
    assert output_fps({"fps": 120.0, "fps_rational": "120/1"}) == "60"
    assert output_fps({"fps": None}) == "30"


def test_duplicate_base_names_rejected() -> None:
    steps = [StepSpec(step_number=1, title="Same", start=0, end=2), StepSpec(step_number=1, title="Same", start=3, end=5)]
    with pytest.raises(ValueError, match="Duplicate clip output names"):
        check_unique_base_names(steps)


def test_fingerprint_ignores_status_and_id_but_tracks_logo(tmp_path: Path) -> None:
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x" * 10)
    logo = tmp_path / "logo.png"
    logo.write_bytes(b"a")
    step = StepSpec(step_number=1, title="t", start=0, end=2)
    style = RenderStyle(logo_path=str(logo))
    h1 = clip_fingerprint(src, step, style, "cpu", None)
    h2 = clip_fingerprint(src, step.model_copy(update={"status": "approved", "clip_id": "abc"}), style, "cpu", None)
    assert h1 == h2
    logo.write_bytes(b"different logo bytes")
    assert clip_fingerprint(src, step, style, "cpu", None) != h1


def test_fcpxml_offsets_are_contiguous_at_2997(tmp_path: Path) -> None:
    steps = [
        StepSpec(step_number=1, title="A", segments=[[1.013, 3.377], [5.111, 7.919]]),
        StepSpec(step_number=2, title="B", start=10.007, end=12.521),
    ]
    meta = {"fps": 29.97, "width": 1920, "height": 1080, "duration_sec": 30.0, "has_audio": True}
    out = write_fcpxml(tmp_path / "v.mp4", meta, steps, tmp_path / "t.fcpxml")
    root = ET.parse(out).getroot()
    assert root.find(".//format").get("name") == "FFVideoFormat1080p2997"

    def t(v: str) -> Fraction:
        return Fraction(v.rstrip("s"))

    clips = root.findall(".//asset-clip")
    expected = Fraction(0)
    for c in clips:
        assert t(c.get("offset")) == expected
        expected += t(c.get("duration"))
    assert t(root.find(".//sequence").get("duration")) == expected


def test_speed_scaling_of_word_times(tmp_path: Path) -> None:
    tr = tmp_path / "t.json"
    tr.write_text(json.dumps({"segments": [{"start": 0, "end": 2, "text": "a", "words": [
        {"word": "a", "start": 1.0, "end": 1.02}]}]}), encoding="utf-8")
    words = extract_words_for_window(tr, 0.0, 2.0, speed=2.0)
    assert words[0]["start"] == pytest.approx(0.5)
    assert words[0]["end"] == pytest.approx(0.525)  # (1.0 + 0.05) / 2, not 0.5 + 0.05/2 twice


def test_ass_uses_requested_font_and_stays_non_overlapping(tmp_path: Path) -> None:
    words = [{"word": f"w{i}", "start": i * 0.3, "end": i * 0.3 + 0.35} for i in range(12)]
    out = write_ass_subtitles(words, tmp_path / "c.ass", font_name="Inter")
    text = out.read_text(encoding="utf-8")
    assert "Style: Default,Inter," in text
    events = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]

    def secs(ts: str) -> float:
        h, m, s = ts.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    spans = [(secs(e.split(",")[1]), secs(e.split(",")[2])) for e in events]
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))
    assert all("\\an8\\pos(" in e for e in events)


def test_brand_env_var_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom = tmp_path / "my_brand.json"
    custom.write_text(json.dumps({"brand_name": "ENV BRAND"}), encoding="utf-8-sig")  # BOM tolerated
    monkeypatch.setenv(brand_mod.BRAND_ENV_VAR, str(custom))
    profile = brand_mod.load_brand_profile()
    assert profile.brand_name == "ENV BRAND"
    assert profile.loaded_from == str(custom.resolve())


def test_brand_user_config_dir_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(brand_mod.BRAND_ENV_VAR, raising=False)
    monkeypatch.setattr(brand_mod, "user_config_dir", lambda: tmp_path)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brand.json").write_text(json.dumps({"brand_name": "USER CFG"}), encoding="utf-8")
    candidates = brand_mod.brand_search_paths()
    assert tmp_path / "brand.json" in candidates


def test_explicit_missing_brand_path_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        brand_mod.load_brand_profile(tmp_path / "nope.json")


def test_auto_model_resolution() -> None:
    assert resolve_model_size("auto", "cuda") == "large-v3-turbo"
    assert resolve_model_size("auto", "cpu") == "small"
    assert resolve_model_size("base", "cuda") == "base"


def test_tool_errors_reach_the_model() -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    from step_shorts.server import mcp

    with pytest.raises(ToolError, match="Video not found"):
        asyncio.run(mcp.call_tool("inspect_video", {"video_path": "Z:/definitely/missing.mp4"}))


def test_tool_schemas_hide_context_param() -> None:
    from step_shorts.server import mcp

    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    assert {"launch_review_ui", "stop_review_ui", "render_step_shorts"} <= set(tools)
    for t in tools.values():
        assert "ctx" not in t.input_schema.get("properties", {})


# ---------------------------------------------------------------- round 3 improvements


def _words_transcript(tmp_path: Path, words: list[tuple[str, float, float]]) -> Path:
    path = tmp_path / "words.json"
    ws = [{"word": w, "start": s, "end": e} for w, s, e in words]
    path.write_text(json.dumps({"segments": [{"id": 0, "start": ws[0]["start"], "end": ws[-1]["end"],
                                              "text": " ".join(w for w, _, _ in words), "words": ws}]}), encoding="utf-8")
    return path


def test_snap_moves_edges_out_of_words(tmp_path: Path) -> None:
    from step_shorts.subtitles import snap_segments_to_words

    t = _words_transcript(tmp_path, [
        ("let", 9.0, 9.2), ("it", 9.25, 9.4), ("go.", 9.45, 9.8),       # sentence ends
        ("So", 10.2, 10.4), ("pour", 10.45, 10.9), ("slowly", 11.0, 11.6),
        ("and", 11.7, 11.9), ("wait.", 12.0, 12.5), ("Next", 13.0, 13.4),
    ])
    # start inside 'go.' (end of the previous sentence) -> start after it; end inside 'slowly' -> keep the word
    segs, changes = snap_segments_to_words(t, [(9.6, 11.3)])
    assert segs == [(9.95, 11.65)]  # end pad is capped at half the gap before 'and'
    assert {c["word"] for c in changes} == {"go.", "slowly"}
    # start inside 'pour' -> keep it (start just before); end inside 'Next' (new sentence) -> stop before it
    segs, _ = snap_segments_to_words(t, [(10.6, 13.2)])
    assert segs[0][0] == pytest.approx(10.425, abs=0.006) and segs[0][1] == pytest.approx(12.92)
    # idempotent, and edges already in gaps are untouched
    assert snap_segments_to_words(t, segs)[1] == []
    assert snap_segments_to_words(t, [(9.9, 12.7)]) == ([(9.9, 12.7)], [])


def test_captions_only_show_words_heard_inside_the_clip(tmp_path: Path) -> None:
    t = _words_transcript(tmp_path, [("cut", 0.9, 1.3), ("kept", 1.5, 1.9), ("tail", 2.8, 3.4)])
    words = [w["word"] for w in extract_words_for_window(t, 1.2, 3.0)]
    assert words == ["kept"]  # 'cut' is mostly before the clip, 'tail' mostly after


def test_caption_fixes_match_accented_words() -> None:
    from step_shorts.subtitles import apply_caption_fixes

    out = apply_caption_fixes([{"word": "Café,", "start": 0, "end": 1}], {"café": "Cafe Rio"})
    assert [w["word"] for w in out] == ["Cafe", "Rio,"]


def test_title_layout_shrinks_then_warns() -> None:
    from step_shorts.render import layout_title

    font, lines, warn = layout_title("Level Formwork with Stakes")
    assert warn is None and lines == ["Level Formwork with Stakes"]
    _, lines, warn = layout_title("How to Build a Sturdy Timber Workbench for a Small Home Workshop on a Budget")
    assert warn is None and len(lines) <= 3
    _, lines, warn = layout_title(" ".join(["Extraordinarily"] * 14))
    assert warn and len(lines) == 3 and lines[-1].endswith("…")


def test_every_framing_mode_normalises_fps() -> None:
    for framing in ("branded_letterbox", "blur_bg", "crop_center", "crop_custom"):
        step = StepSpec(step_number=1, title="x", start=0, end=5, framing=framing)
        graph, _, _ = _build_vertical_filter(step, RenderStyle(), has_subtitles=False, fps="60")
        assert "fps=60:eof_action=pass" in graph


def test_find_transcript_for_matches_source(tmp_path: Path) -> None:
    from step_shorts.render import find_transcript_for

    video = tmp_path / "demo.mp4"
    video.write_bytes(b"x" * 100)
    work = tmp_path / "demo_work"
    work.mkdir()
    assert find_transcript_for(video) is None
    other = work / "transcript_base.json"
    other.write_text(json.dumps({"source_size": 999, "segments": [{"text": "a"}]}), encoding="utf-8")
    assert find_transcript_for(video) is None  # transcript of a different file version
    good = work / "transcript_small.json"
    good.write_text(json.dumps({"source_size": 100, "segments": [{"text": "a"}]}), encoding="utf-8")
    assert find_transcript_for(video) == good


def test_resolve_project_paths_follows_moved_folder(tmp_path: Path) -> None:
    from step_shorts.render import resolve_project_paths

    (tmp_path / "proj" / "out").mkdir(parents=True)
    video = tmp_path / "proj" / "v.mp4"
    video.write_bytes(b"x")
    manifest = {"video_path": "Z:/gone/v.mp4", "video_path_rel": "../v.mp4",
                "transcript_json_path": "Z:/gone/t.json", "transcript_json_path_rel": "../t.json"}
    v, t = resolve_project_paths(manifest, tmp_path / "proj" / "out" / "project.json")
    assert v == video.resolve() and t is None


def test_render_lock_is_exclusive(tmp_path: Path) -> None:
    from step_shorts.render import RenderLock

    with RenderLock(tmp_path):
        with pytest.raises(RuntimeError, match="Another render is already running"):
            with RenderLock(tmp_path):
                pass
    with RenderLock(tmp_path):  # released after use
        pass


def test_whisper_model_is_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    import faster_whisper

    from step_shorts import transcribe as tr

    loads: list[str] = []

    class FakeModel:
        def __init__(self, name: str, **_: object) -> None:
            loads.append(name)

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    tr.release_model()
    try:
        a = tr._load_model("tiny", "cpu", "int8")
        b = tr._load_model("tiny", "cpu", "int8")
        tr._load_model("base", "cpu", "int8")
        assert a is b and loads == ["tiny", "base"]
    finally:
        tr.release_model()
