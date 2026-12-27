"""Regression tests for the hardening pass: cancellation/timeouts, strict fields, sign-in codes, planner coverage."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

import step_shorts
from step_shorts import brand as brand_mod
from step_shorts import media
from step_shorts import review_server as review_mod
from step_shorts import settings as settings_mod
from step_shorts.planner import heuristic_plan, plan_to_steps
from step_shorts.render import RenderStyle, StepSpec, render_step_shorts
from step_shorts.review_server import LoginCodes, create_review_app

from .conftest import needs_ffmpeg
from .test_review_server import TOKEN, _client, _fake_project

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


# ---------------------------------------------------------------- processes


def test_run_process_stops_on_cancel() -> None:
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(media.Cancelled):
        media.run_process(SLEEPER, cancel=cancel)
    assert time.monotonic() - started < 10


def test_run_process_times_out_with_a_readable_error() -> None:
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="did not finish within"):
        media.run_process(SLEEPER, timeout=0.5)
    assert time.monotonic() - started < 10


def test_run_process_returns_output_and_exit_code() -> None:
    proc = media.run_process([sys.executable, "-c", "import sys; print('hi'); sys.exit(3)"])
    assert proc.returncode == 3 and proc.stdout.strip() == "hi"


def test_timeout_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STEP_SHORTS_FFMPEG_TIMEOUT", "90")
    assert media.process_timeout_sec() == 90
    monkeypatch.setenv("STEP_SHORTS_FFMPEG_TIMEOUT", "not a number")
    assert media.process_timeout_sec() == 7200


def test_encoder_and_worker_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media, "nvenc_available", lambda: False)
    assert media.resolve_encoder("auto") == "cpu"
    monkeypatch.setattr(media, "nvenc_available", lambda: True)
    assert media.resolve_encoder("auto") == "nvenc"
    assert media.resolve_encoder("cpu") == "cpu" and media.resolve_encoder("nvenc") == "nvenc"
    monkeypatch.setattr(media.os, "cpu_count", lambda: 4)
    assert media.default_render_workers("cpu") == 1  # libx264 already uses every core
    monkeypatch.setattr(media.os, "cpu_count", lambda: 32)
    assert media.default_render_workers("cpu") == 4


# ---------------------------------------------------------------- strict fields & ranges


def test_unknown_step_and_style_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match="crop_x"):
        StepSpec(step_number=1, title="A", start=0, end=5, crop_x=0.3)
    with pytest.raises(ValidationError, match="txt"):
        StepSpec(step_number=1, title="A", start=0, end=5, callouts=[{"at": 1, "txt": "40 mm"}])
    with pytest.raises(ValidationError, match="accent"):
        RenderStyle(accent="#fff")


def test_render_tool_schema_describes_step_fields() -> None:
    from step_shorts.server import mcp

    tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    schema = json.dumps(tools["render_step_shorts"].input_schema)
    for field in ("crop_keyframes", "callouts", "export_landscape", "fast_audio"):
        assert field in schema
    assert '"nvenc"' in schema and '"auto"' in schema  # encoder is an enum, not a free string


@needs_ffmpeg
def test_range_past_the_end_fails_that_clip_and_overshoot_is_trimmed(tmp_path: Path, synthetic_video: Path) -> None:
    res = render_step_shorts(
        synthetic_video,
        [
            {"step_number": 1, "title": "Fits", "start": 1.0, "end": 3.0},
            {"step_number": 2, "title": "Overshoots", "start": 4.0, "end": 60.0},
            {"step_number": 3, "title": "Beyond", "start": 90.0, "end": 95.0},
        ],
        output_dir=tmp_path / "out",
        style={"burn_subtitles": False, "qa_checks": False},
    )
    assert res["clips_failed"] == 1
    assert "after the end of the video" in res["failed_clips"][0]["error"]
    assert any("trimmed" in w for w in res["warnings"])
    manifest = json.loads(Path(res["project_json_path"]).read_text(encoding="utf-8"))
    assert manifest["steps"][1]["end"] == pytest.approx(6.0, abs=0.1)
    assert manifest["max_workers"] is None  # "choose for this machine" survives a re-render


@needs_ffmpeg
def test_cancelled_render_raises_and_leaves_no_partial_files(tmp_path: Path, synthetic_video: Path) -> None:
    cancel = threading.Event()
    cancel.set()
    out = tmp_path / "out"
    with pytest.raises(media.Cancelled):
        render_step_shorts(
            synthetic_video, [{"step_number": 1, "title": "A", "start": 0.5, "end": 3.0}], output_dir=out,
            style={"burn_subtitles": False}, cancel=cancel,
        )
    assert not list(out.glob("*.mp4")) and not list(out.glob(".*partial*"))


# ---------------------------------------------------------------- review server


def test_render_trigger_failure_does_not_leave_the_job_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(_fake_project(tmp_path))
    steps = client.get("/api/project").json()["steps"]

    def locked(_path: Path, _data: dict) -> None:
        raise PermissionError("project.json is locked by another program")

    monkeypatch.setattr(review_mod, "_write_json_atomic", locked)
    res = client.post("/api/render", json={"steps": steps})
    assert res.status_code == 500 and "locked" in res.json()["error"]
    assert client.get("/api/render_status").json()["job"]["running"] is False
    monkeypatch.undo()
    assert client.post("/api/save", json={"steps": steps}).status_code == 200  # not stuck "busy"


def test_failed_waveform_decode_is_not_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    wf = review_mod._Waveform(video, tmp_path / "cache")
    monkeypatch.setattr(review_mod, "run_process", lambda cmd, **_k: subprocess.CompletedProcess(cmd, 1, b"", b"boom"))
    assert wf.peaks().size == 0
    assert not list((tmp_path / "cache").glob("*.npy")) if (tmp_path / "cache").exists() else True
    pcm = (np.sin(np.linspace(0, 200, 4000)) * 20000).astype(np.int16).tobytes()
    monkeypatch.setattr(review_mod, "run_process", lambda cmd, **_k: subprocess.CompletedProcess(cmd, 0, pcm, b""))
    assert wf.peaks().size > 0  # the next request decoded again instead of serving the failure


def test_non_ascii_token_is_a_401_not_a_500(tmp_path: Path) -> None:
    app = create_review_app(_fake_project(tmp_path), token=TOKEN)
    anon = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False)
    assert anon.get("/api/project", headers={"X-Studio-Token": "caf\xe9".encode("latin-1")}).status_code == 401


def test_login_codes_are_single_use_and_expire() -> None:
    codes = LoginCodes(ttl_sec=60)
    code = codes.mint()
    assert codes.redeem(code) and not codes.redeem(code)
    assert not codes.redeem("made-up")
    expired = LoginCodes(ttl_sec=-1).mint()
    assert not LoginCodes(ttl_sec=-1).redeem(expired)


# ---------------------------------------------------------------- hub sign-in & settings


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg = tmp_path / "config"
    monkeypatch.setenv("STEP_SHORTS_CONFIG_DIR", str(cfg))
    monkeypatch.setattr(settings_mod, "_keyring", lambda: None)
    return cfg


def test_sign_in_link_uses_a_one_time_code(config: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from step_shorts import hub

    monkeypatch.setattr(hub, "load_brand_profile", lambda _p=None: brand_mod.BrandProfile(videos_dir=str(tmp_path)))
    app = hub.create_hub_app()
    token = app.state.token
    client = TestClient(app, base_url="http://127.0.0.1:8765", follow_redirects=False)
    assert client.post("/api/hub/login_code").status_code == 401  # only a signed-in caller can mint one
    code = client.post("/api/hub/login_code", headers={"X-Studio-Token": token}).json()["code"]
    assert token not in code

    first = client.get(f"/?code={code}&q=oven")
    assert first.status_code == 303 and first.headers["location"] == "/?q=oven"  # the code is gone from the URL
    assert "step_shorts_token=" in first.headers["set-cookie"]
    assert client.get("/").status_code == 200  # the cookie signs in from now on

    fresh = TestClient(app, base_url="http://127.0.0.1:8765", follow_redirects=False)
    assert fresh.get(f"/?code={code}").status_code == 401  # a used code is worthless


def test_rotating_the_token_signs_everyone_out(config: Path) -> None:
    old = settings_mod.studio_token()
    new = settings_mod.rotate_studio_token()
    assert new != old and settings_mod.studio_token() == new


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_secret_files_are_created_user_only(config: Path) -> None:
    settings_mod.studio_token()
    settings_mod.set_api_key("openai", "sk-test-1234567890")
    for name in ("studio_auth.json", "secrets.json"):
        assert (config / name).stat().st_mode & 0o077 == 0


# ---------------------------------------------------------------- planner, brand, version


def test_automatic_split_covers_the_whole_video() -> None:
    # 30 minutes of speech and room for 12 clips: every part of the video must land in a clip.
    segs = [{"start": i * 4.0, "end": i * 4.0 + 3.5, "text": f"sentence number {i} here"} for i in range(450)]
    plan = heuristic_plan(segs, duration=1800.0, max_sec=None, max_clips=12)
    assert len(plan["clips"]) <= 12 and "coverage_warning" not in plan
    assert plan["clips"][-1]["segments"][0]["end"] >= 1790
    steps, _ = plan_to_steps(plan, 1800.0, None)
    assert len(steps) == len(plan["clips"])


def test_automatic_split_says_so_when_it_cannot_cover_everything() -> None:
    segs = [{"start": i * 4.0, "end": i * 4.0 + 3.5, "text": f"sentence number {i} here"} for i in range(450)]
    plan = heuristic_plan(segs, duration=1800.0, max_sec=30, max_clips=12)  # 12 x 30 s can't hold 30 minutes
    assert len(plan["clips"]) == 12
    assert "Only the first" in plan["coverage_warning"]
    assert all(c["segments"][0]["end"] - c["segments"][0]["start"] <= 30 for c in plan["clips"])


def test_init_brand_writes_a_loadable_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(brand_mod.BRAND_ENV_VAR, raising=False)
    monkeypatch.setattr(brand_mod, "user_config_dir", lambda: tmp_path / "cfg")
    dest = brand_mod.init_brand()
    assert dest == tmp_path / "cfg" / "brand.json"
    assert brand_mod.load_brand_profile(dest).aspect == "9:16"
    with pytest.raises(FileExistsError):
        brand_mod.init_brand()
    assert brand_mod.init_brand(force=True) == dest


def test_version_matches_the_installed_package() -> None:
    from importlib.metadata import version

    assert step_shorts.__version__ == version("step-shorts-mcp")


def test_misspelled_tool_arguments_reach_the_model() -> None:
    from mcp.server.mcpserver.exceptions import ToolError

    from step_shorts.server import mcp

    bad_step = [{"step_number": 1, "title": "A", "start": 0, "end": 5, "crop_x": 0.3}]
    with pytest.raises(ToolError, match="crop_x"):
        asyncio.run(mcp.call_tool("render_step_shorts", {"video_path": "Z:/missing.mp4", "steps": bad_step}))
    with pytest.raises(ToolError, match="'cpu', 'nvenc' or 'auto'"):
        asyncio.run(mcp.call_tool("render_step_shorts", {"video_path": "Z:/missing.mp4", "steps": [], "encoder": "gpu"}))
