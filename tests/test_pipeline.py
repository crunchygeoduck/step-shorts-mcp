"""FFmpeg integration tests for rendering and speech cleaning."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from step_shorts import render as render_mod
from step_shorts.render import render_project, render_step_shorts
from step_shorts.speech_clean import clean_speech_video

from .conftest import needs_ffmpeg, write_transcript

pytestmark = needs_ffmpeg


def _durations(path: str) -> dict[str, float]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    return {s["codec_type"]: float(s["duration"]) for s in json.loads(out)["streams"]}


def test_jump_cut_audio_stays_in_sync(tmp_path: Path, synthetic_video: Path) -> None:
    out = render_step_shorts(
        synthetic_video,
        steps=[{"step_number": 1, "title": "Cuts", "segments": [[0.2, 1.4], [1.9, 2.8], [3.1, 4.4], [4.6, 5.8]]}],
        output_dir=tmp_path,
        transcript_json_path=write_transcript(tmp_path / "t.json"),
        style={"snap_to_words": False},  # keep the exact segment lengths for this sync check
    )
    d = _durations(out["clips"][0]["short_path"])
    assert d["video"] == pytest.approx(4.6, abs=0.02)  # 1.2 + 0.9 + 1.3 + 1.2; loudnorm used to drop the tail
    assert abs(d["audio"] - d["video"]) < 0.03  # acrossfade used to lose 30ms per cut


def test_failed_clip_does_not_abort_batch(tmp_path: Path, synthetic_video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = render_mod._render_single_step

    def flaky(src_path, has_audio, step, *args, **kwargs):  # type: ignore[no-untyped-def]
        if step.title == "Broken":
            raise RuntimeError("FFmpeg failed on step 2:\nsimulated error")
        return real(src_path, has_audio, step, *args, **kwargs)

    monkeypatch.setattr(render_mod, "_render_single_step", flaky)
    out = render_step_shorts(
        synthetic_video,
        steps=[
            {"step_number": 1, "title": "Good", "start": 0.0, "end": 2.0},
            {"step_number": 2, "title": "Broken", "start": 2.0, "end": 4.0},
        ],
        output_dir=tmp_path,
    )
    assert out["ok"] is False and out["clips_failed"] == 1 and out["clips_rendered"] == 1
    assert "simulated error" in out["failed_clips"][0]["error"]
    manifest = json.loads(Path(out["project_json_path"]).read_text(encoding="utf-8"))
    broken = manifest["rendered_clips"][1]
    assert broken["clip_hash"] is None and broken["error"]
    assert "Render failed" in Path(out["review_html_path"]).read_text(encoding="utf-8")

    monkeypatch.setattr(render_mod, "_render_single_step", real)
    again = render_project(out["project_json_path"])
    assert again["ok"] and again["clips_skipped_unchanged"] == 1 and again["clips_rendered"] == 1


def test_renderer_version_bump_invalidates_cache(tmp_path: Path, synthetic_video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = render_step_shorts(synthetic_video, steps=[{"step_number": 1, "title": "A", "start": 0, "end": 1.5}], output_dir=tmp_path)
    assert render_project(out["project_json_path"])["clips_skipped_unchanged"] == 1
    monkeypatch.setattr(render_mod, "RENDERER_VERSION", "test-bump")
    assert render_project(out["project_json_path"])["clips_rendered"] == 1


def test_landscape_copy_only_on_keyframe(tmp_path: Path, synthetic_video: Path) -> None:
    out = render_step_shorts(
        synthetic_video,
        steps=[
            {"step_number": 1, "title": "On keyframe", "start": 2.0, "end": 4.0, "export_landscape": True},
            {"step_number": 2, "title": "Off keyframe", "start": 2.37, "end": 4.0, "export_landscape": True},
        ],
        output_dir=tmp_path,
    )
    modes = [c["landscape_mode"] for c in out["clips"]]
    assert modes == ["copy", "reencode"]
    assert _durations(out["clips"][1]["landscape_path"])["video"] == pytest.approx(1.63, abs=0.05)


def test_speech_clean_cache_tracks_strength_and_warns(tmp_path: Path, synthetic_video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("step_shorts.speech_clean.resolve_speech_isolator", lambda _p=None: None)
    first = clean_speech_video(synthetic_video, output_dir=tmp_path, strength=50)
    assert first["cached"] is False and "fallback" in first["warning"]
    again = clean_speech_video(synthetic_video, output_dir=tmp_path, strength=50)
    assert again["cached"] is True and "fallback" in again["warning"]
    stronger = clean_speech_video(synthetic_video, output_dir=tmp_path, strength=90)
    assert stronger["cached"] is False and stronger["strength"] == 90


def test_cached_fallback_is_redone_when_isolator_appears(tmp_path: Path, synthetic_video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("step_shorts.speech_clean.resolve_speech_isolator", lambda _p=None: None)
    clean_speech_video(synthetic_video, output_dir=tmp_path, strength=50)

    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        if cmd[0] == "fake-isolator":
            calls.append(cmd)
            Path(tmp_path / f"{synthetic_video.stem}_CLEAN.mp4").write_bytes(b"isolated")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.run(cmd, **kwargs)

    monkeypatch.setattr("step_shorts.speech_clean.resolve_speech_isolator", lambda _p=None: ("exe", ["fake-isolator"]))
    monkeypatch.setattr("step_shorts.speech_clean.subprocess.run", fake_run)
    res = clean_speech_video(synthetic_video, output_dir=tmp_path, strength=50)
    assert calls and "--overwrite" in calls[0]
    assert res["backend"] == "speech-isolator (exe)" and "warning" not in res


def test_smoke_script(synthetic_video: Path) -> None:
    from . import smoke_test

    smoke_test.main()


# ---------------------------------------------------------------- round 3 improvements


def _make_video(path: Path, vcodec: str = "libx264", audio: bool = True, duration: int = 4) -> Path:
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=25:duration={duration}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=330:duration={duration}", "-c:a", "aac"]
    cmd += ["-c:v", vcodec, "-g", "25", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    return path


def test_renamed_and_unexported_clips_remove_old_files(tmp_path: Path, synthetic_video: Path) -> None:
    steps = [
        {"step_number": 1, "title": "Alpha", "start": 0.5, "end": 2.0, "export_landscape": True},
        {"step_number": 2, "title": "Beta", "start": 2.5, "end": 4.0},
    ]
    first = render_step_shorts(synthetic_video, steps, output_dir=tmp_path)
    assert first["removed_files"] == []
    steps[0]["export_landscape"] = False
    steps[1]["title"] = "Beta Renamed"
    second = render_step_shorts(synthetic_video, steps, output_dir=tmp_path)
    assert second["removed_files"] == ["step_01_alpha_web16x9.mp4", "step_02_beta_short.mp4"]
    names = sorted(p.name for p in tmp_path.glob("*.mp4"))
    assert names == ["step_01_alpha_short.mp4", "step_02_beta_renamed_short.mp4"]


def test_render_refuses_while_another_render_holds_the_lock(tmp_path: Path, synthetic_video: Path) -> None:
    with render_mod.RenderLock(tmp_path):
        with pytest.raises(RuntimeError, match="Another render"):
            render_step_shorts(synthetic_video, [{"step_number": 1, "title": "A", "start": 0.5, "end": 2.0}], output_dir=tmp_path)


def test_transcript_is_found_automatically_or_warned(tmp_path: Path, synthetic_video: Path) -> None:
    video = tmp_path / "demo.mp4"
    video.write_bytes(synthetic_video.read_bytes())
    steps = [{"step_number": 1, "title": "A", "start": 0.5, "end": 2.5}]
    none = render_step_shorts(video, steps, output_dir=tmp_path / "a", style={"snap_to_words": False})
    assert none["transcript_json_path"] is None
    assert any("WITHOUT captions" in w for w in none["warnings"])
    assert none["clips"][0]["subtitles_burned"] is False

    work = tmp_path / "demo_work"
    work.mkdir()
    t = write_transcript(work / "transcript_base.json")
    data = json.loads(t.read_text(encoding="utf-8"))
    data["source_size"] = video.stat().st_size
    t.write_text(json.dumps(data), encoding="utf-8")
    found = render_step_shorts(video, steps, output_dir=tmp_path / "b", style={"snap_to_words": False})
    assert found["transcript_json_path"] == str(t.resolve())
    assert found["clips"][0]["subtitles_burned"] is True
    assert any("transcript_base.json" in w for w in found["warnings"])


def test_moved_project_still_renders_and_stays_cached(tmp_path: Path, synthetic_video: Path) -> None:
    import shutil

    from step_shorts.review_server import align_rendered_clips

    orig = tmp_path / "orig"
    (orig / "out").mkdir(parents=True)
    video = orig / "demo.mp4"
    shutil.copy2(synthetic_video, video)
    t = write_transcript(orig / "t.json")
    render_step_shorts(video, [{"step_number": 1, "title": "A", "start": 0.5, "end": 2.5}],
                       output_dir=orig / "out", transcript_json_path=t)
    moved = tmp_path / "moved"
    shutil.copytree(orig, moved)
    shutil.rmtree(orig)

    proj = moved / "out" / "project.json"
    res = render_project(proj)
    assert res["ok"] and res["clips_skipped_unchanged"] == 1  # nothing re-rendered after the move
    assert res["output_dir"] == str(proj.parent)
    manifest = json.loads(proj.read_text(encoding="utf-8"))
    aligned = align_rendered_clips(manifest, proj)
    assert not aligned[0]["stale"] and Path(aligned[0]["short_path"]).is_file()


def test_videos_without_audio_get_clear_errors(tmp_path: Path) -> None:
    from step_shorts.media import detect_dead_air
    from step_shorts.transcribe import transcribe_video

    silent = _make_video(tmp_path / "silent.mp4", audio=False)
    with pytest.raises(ValueError, match="no audio track"):
        detect_dead_air(silent)
    with pytest.raises(ValueError, match="no audio track"):
        transcribe_video(silent, output_dir=tmp_path / "w", model_size="tiny")


def test_non_h264_sources_are_reencoded_for_the_web(tmp_path: Path) -> None:
    src = _make_video(tmp_path / "mpeg4.mp4", vcodec="mpeg4")
    out = render_step_shorts(src, [{"step_number": 1, "title": "A", "start": 1.0, "end": 3.0, "export_landscape": True}],
                             output_dir=tmp_path / "out")
    clip = out["clips"][0]
    assert clip["landscape_mode"] == "reencode"  # keyframe-aligned, but mpeg4 isn't safe to copy onto a website
    codec = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                            "-of", "csv=p=0", clip["landscape_path"]], capture_output=True, text=True).stdout.strip()
    assert codec == "h264"


def test_scene_cuts_are_cached(tmp_path: Path, synthetic_video: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from step_shorts import media

    video = tmp_path / "v.mp4"
    video.write_bytes(synthetic_video.read_bytes())
    first = media.detect_scene_cuts(video)
    assert list((tmp_path / "v_work").glob("scene_cuts_*.json"))

    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("FFmpeg should not run when the cache is valid")

    monkeypatch.setattr(media.subprocess, "run", boom)
    assert media.detect_scene_cuts(video) == first
