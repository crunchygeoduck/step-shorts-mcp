"""Studio Home (hub), installable app, model providers and the New Project flow."""

from __future__ import annotations

import json
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient

from step_shorts import planner as planner_mod
from step_shorts import settings as settings_mod
from step_shorts.brand import BrandProfile
from step_shorts.planner import PlannerError, heuristic_plan, plan_to_steps, propose_clips
from step_shorts.settings import ModelSettings

from .conftest import needs_ffmpeg, write_transcript


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Each test gets its own config folder and no OS keychain (keys go to the file store)."""
    cfg = tmp_path / "config"
    monkeypatch.setenv("STEP_SHORTS_CONFIG_DIR", str(cfg))
    monkeypatch.setattr(settings_mod, "_keyring", lambda: None)
    for env in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    return cfg


def _hub(monkeypatch: pytest.MonkeyPatch, videos_dir: Path) -> tuple[TestClient, str]:
    from step_shorts import hub

    videos_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(hub, "load_brand_profile", lambda _p=None: BrandProfile(videos_dir=str(videos_dir)))
    app = hub.create_hub_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    return client, app.state.token


# ---------------------------------------------------------------- settings & keys


def test_api_key_is_stored_but_never_returned(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, token = _hub(monkeypatch, tmp_path / "videos")
    client.get(f"/?token={token}")  # sign in (cookie)
    r = client.post("/api/hub/model_settings", json={"preset": "openai", "model": "gpt-x", "api_key": "sk-test-1234567890abcd"})
    data = r.json()
    assert data["ok"] and data["has_key"] and data["hint"] == "…abcd" and data["stored"] == "file"
    assert "sk-test" not in r.text
    again = client.get("/api/hub/model_settings")
    assert "sk-test" not in again.text and again.json()["model"] == "gpt-x"
    assert settings_mod.get_api_key("openai") == ("sk-test-1234567890abcd", "file")
    client.post("/api/hub/model_settings", json={"preset": "openai", "clear_api_key": True})
    assert settings_mod.get_api_key("openai") == (None, "none")


def test_env_var_key_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key-123456789")
    assert settings_mod.get_api_key("anthropic") == ("env-key-123456789", "env:ANTHROPIC_API_KEY")
    assert settings_mod.key_status("anthropic")["source"] == "env:ANTHROPIC_API_KEY"


# ---------------------------------------------------------------- planning


def test_plan_is_repaired_into_valid_steps() -> None:
    plan = {"clips": [
        {"category": "step", "title": "Mix", "segments": [{"start": 10, "end": 30}, {"start": 25, "end": 40}], "description": "d", "hashtags": ["#diy"]},
        {"category": "step", "title": "Mix", "segments": [{"start": 50, "end": 200}], "description": "", "hashtags": []},
        {"category": "tip", "title": "Gloves", "segments": [[300, 320]], "description": "", "hashtags": []},
        {"category": "step", "title": "Bad", "segments": [{"start": 95, "end": 96}], "description": "", "hashtags": []},
        {"category": "step", "title": "Beyond", "segments": [{"start": 500, "end": 600}], "description": "", "hashtags": []},
    ]}
    steps, warnings = plan_to_steps(plan, duration=330.0, max_sec=60)
    assert [s["title"] for s in steps] == ["Mix", "Mix", "Gloves"]  # file names differ by step number
    assert (steps[0]["start"], steps[0]["end"]) == (10.0, 40.0)  # overlapping ranges merged
    assert steps[0]["hashtags"] == ["diy"]
    assert steps[1]["end"] - steps[1]["start"] == pytest.approx(60.0)  # trimmed to the max
    assert steps[2]["category"] == "tip" and steps[2]["step_number"] == 1
    assert any("Trimmed" in w for w in warnings) and any("Skipped" in w for w in warnings)


def test_heuristic_split_respects_max() -> None:
    segs = [{"start": i * 4.0, "end": i * 4.0 + 3.5, "text": f"sentence number {i} here"} for i in range(60)]
    plan = heuristic_plan(segs, duration=240.0, max_sec=30, max_clips=50)
    steps, _ = plan_to_steps(plan, 240.0, 30)
    assert len(steps) >= 6
    assert all(s["end"] - s["start"] <= 30 for s in steps)


def test_fenced_or_wrapped_json_is_accepted() -> None:
    assert planner_mod._parse_json_text('Sure!\n```json\n{"clips": [], "notes": "x"}\n```')["notes"] == "x"
    assert planner_mod._parse_json_text('[{"title": "a"}]')["clips"] == [{"title": "a"}]
    with pytest.raises(PlannerError):
        planner_mod._parse_json_text("no json here")


def _transcript(tmp_path: Path) -> Path:
    return write_transcript(tmp_path / "t.json")


def test_openai_compatible_retries_without_json_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        assert request.headers.get("authorization") == "Bearer k-123456789"
        if "response_format" in body:
            return httpx.Response(500, json={"error": {"message": "grammar stack error"}})
        content = json.dumps({"clips": [{"category": "step", "title": "Words", "segments": [{"start": 0.2, "end": 5.8}],
                                         "description": "", "hashtags": []}], "notes": "ok"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    real_client = httpx.Client
    monkeypatch.setattr(planner_mod.httpx if hasattr(planner_mod, "httpx") else httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    settings_mod.set_api_key("custom", "k-123456789")
    s = ModelSettings(preset="custom", base_url="http://fake.local/v1", model="any-model")
    res = propose_clips(_transcript(tmp_path), "[0:00] words", 6.0, s, max_sec=60)
    assert [st["title"] for st in res["steps"]] == ["Words"] and res["notes"] == "ok"
    assert "response_format" in calls[0] and "response_format" not in calls[1]


def test_openai_compatible_auth_error_is_readable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(lambda r: httpx.Response(401)), **kw))
    s = ModelSettings(preset="openai", model="gpt-x")
    with pytest.raises(PlannerError, match="rejected the API key"):
        propose_clips(_transcript(tmp_path), "x", 6.0, s)


class _FakeStream:
    def __init__(self, msg: SimpleNamespace) -> None:
        self.msg = msg

    def __enter__(self) -> "_FakeStream":
        return self

    def __exit__(self, *a: object) -> None:
        return None

    def get_final_message(self) -> SimpleNamespace:
        return self.msg


def _fake_anthropic(monkeypatch: pytest.MonkeyPatch, stop_reason: str = "end_turn") -> list[dict]:
    import anthropic

    seen: list[dict] = []
    text = json.dumps({"clips": [{"category": "step", "title": "Claude clip", "segments": [{"start": 0.2, "end": 5.8}],
                                  "description": "desc", "hashtags": ["grill"]}], "notes": ""})
    msg = SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])

    @contextmanager
    def stream(**kwargs):
        seen.append(kwargs)
        yield _FakeStream(msg)

    client = SimpleNamespace(messages=SimpleNamespace(stream=stream), beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    monkeypatch.setattr(planner_mod, "_anthropic_client", lambda s: (anthropic, client))
    return seen


def test_claude_uses_structured_output_and_refusal_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _fake_anthropic(monkeypatch)
    res = propose_clips(_transcript(tmp_path), "x", 6.0, ModelSettings(preset="anthropic", effort="high"))
    assert res["steps"][0]["title"] == "Claude clip" and res["planner"].endswith("claude-opus-5-5")
    kw = seen[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["effort"] == "high" and kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]


def test_claude_refusal_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_anthropic(monkeypatch, stop_reason="refusal")
    with pytest.raises(PlannerError, match="declined"):
        propose_clips(_transcript(tmp_path), "x", 6.0, ModelSettings(preset="anthropic"))


# ---------------------------------------------------------------- hub, cookie sign-in, PWA


def test_hub_signs_in_with_cookie_and_serves_app_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, token = _hub(monkeypatch, tmp_path / "videos")
    assert client.get("/").status_code == 401
    for public in ("/manifest.webmanifest", "/sw.js", "/icons/icon-192.png", "/icons/maskable-512.png"):
        assert client.get(public).status_code == 200, public
    manifest = client.get("/manifest.webmanifest").json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/"
    first = client.get(f"/?token={token}")
    assert first.status_code == 200 and "step_shorts_token=" in first.headers.get("set-cookie", "")
    assert "HttpOnly" in first.headers["set-cookie"] and "SameSite=Strict" in first.headers["set-cookie"]
    assert client.get("/api/hub/state").json()["ok"]  # cookie only from here on
    evil = TestClient(client.app, base_url="http://127.0.0.1:8765")
    assert evil.post("/api/hub/forget", json={"id": "x"}, headers={"Origin": "http://evil.example", "X-Studio-Token": token}).status_code == 403


def test_projects_open_inside_the_hub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from .test_review_server import _fake_project

    proj = _fake_project(tmp_path / "p", n=2)
    client, token = _hub(monkeypatch, tmp_path / "videos")
    client.get(f"/?token={token}")
    opened = client.post("/api/hub/open", json={"project_json_path": str(proj.parent)}).json()
    assert opened["ok"] and opened["url"].startswith("/p/")
    page = client.get(opened["url"])
    assert page.status_code == 200 and f'window.STUDIO_BASE = "{opened["url"].rstrip("/")}"' in page.text
    view = client.get(opened["url"] + "api/project").json()
    assert len(view["steps"]) == 2
    assert client.get(opened["url"] + "media/step_01_clip_1_short.mp4").content == b"video-0"
    state = client.get("/api/hub/state").json()
    assert state["projects"][0]["clips"] == 2
    assert client.get("/p/doesnotexist/").status_code == 404


def test_dropped_video_is_saved_to_the_videos_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, token = _hub(monkeypatch, tmp_path / "videos")
    client.get(f"/?token={token}")
    r = client.post("/api/hub/upload", content=b"\x00" * 2048, headers={"X-Filename": "../My Build?.MP4"})
    data = r.json()
    assert data["ok"] and Path(data["path"]).parent == (tmp_path / "videos") and Path(data["path"]).name == "My Build_.mp4"
    second = client.post("/api/hub/upload", content=b"\x01", headers={"X-Filename": "My Build?.mp4"}).json()
    assert Path(second["path"]).name == "My Build__2.mp4"  # never overwrites
    bad = client.post("/api/hub/upload", content=b"x", headers={"X-Filename": "notes.txt"})
    assert bad.status_code == 400


@needs_ffmpeg
def test_new_project_from_a_video(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, synthetic_video: Path) -> None:
    import shutil

    from step_shorts import hub

    videos = tmp_path / "videos"
    client, token = _hub(monkeypatch, videos)
    video = videos / "grill_demo.mp4"
    shutil.copy(synthetic_video, video)
    tr = write_transcript(tmp_path / "transcript.json")
    monkeypatch.setattr(hub, "transcribe_video", lambda *a, **k: {"transcript_json_path": str(tr)})
    client.get(f"/?token={token}")
    r = client.post("/api/hub/new", json={"video_path": str(video), "planner": "auto", "aspect": "1:1",
                                          "target_platforms": ["Custom"], "custom_max_sec": 30})
    assert r.status_code == 202, r.text
    deadline = time.time() + 180
    job = {}
    while time.time() < deadline:
        job = client.get("/api/hub/job").json()["job"]
        if not job["running"]:
            break
        time.sleep(0.5)
    assert job["error"] is None, job
    result = job["result"]
    assert result["clips"] >= 1 and result["planner"] == "automatic split"
    manifest = json.loads(Path(result["project_json_path"]).read_text(encoding="utf-8"))
    assert manifest["style"]["aspect"] == "1:1" and manifest["style"]["custom_max_sec"] == 30
    assert client.get(result["url"] + "api/project").json()["rendered_clips"][0]["error"] is None
    busy_free = client.post("/api/hub/new", json={"video_path": str(tmp_path / "missing.mp4")})
    assert busy_free.status_code == 400


# ---------------------------------------------------------------- job states: stages, errors, retry, cancel


def _wait_job(client: TestClient, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get("/api/hub/job").json()["job"]
        if not job["running"]:
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def _job_hub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[TestClient, dict, dict]:
    """Hub with a faked (instant) video, transcript and render, counting the transcriptions."""
    from step_shorts import hub

    client, token = _hub(monkeypatch, tmp_path / "videos")
    client.get(f"/?token={token}")
    video = tmp_path / "videos" / "build.mp4"
    video.write_bytes(b"x")
    tr = write_transcript(tmp_path / "transcript.json")
    calls = {"transcribe": 0, "render": 0}

    def transcribe(*_a, progress_cb=None, **_k):
        calls["transcribe"] += 1
        progress_cb(3, 6, "")
        return {"transcript_json_path": str(tr)}

    def render(_video, steps, output_dir, progress_cb, **_k):
        calls["render"] += 1
        progress_cb(1, 1, "Rendered")
        Path(output_dir).mkdir(parents=True)
        path = Path(output_dir) / "project.json"
        steps = [{**s, "clip_id": f"c{i}"} for i, s in enumerate(steps)]
        recs = [{"error": "Too long", "too_long": True} for _ in steps]
        path.write_text(json.dumps({"video_path": str(video), "steps": steps, "rendered_clips": recs}), encoding="utf-8")
        return {"project_json_path": str(path), "clips_failed": len(steps)}

    monkeypatch.setattr(hub, "inspect_video", lambda _v: {"has_audio": True, "duration_sec": 6.0})
    monkeypatch.setattr(hub, "detect_scene_cuts", lambda _v, **_k: [])
    monkeypatch.setattr(hub, "transcribe_video", transcribe)
    monkeypatch.setattr(hub, "render_step_shorts", render)
    return client, {"video_path": str(video), "target_platforms": ["Custom"], "custom_max_sec": 30}, calls


def test_failed_plan_can_be_retried_without_transcribing_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from step_shorts import hub

    client, body, calls = _job_hub(monkeypatch, tmp_path)
    real = hub.propose_clips

    def plan(_t, _r, _d, settings, **kw):
        if settings.kind != "none":
            raise PlannerError("The key was rejected.", code="auth")
        return real(_t, _r, _d, settings, **kw)

    monkeypatch.setattr(hub, "propose_clips", plan)
    assert client.post("/api/hub/retry", json={}).status_code == 400  # nothing to retry yet
    client.post("/api/hub/model_settings", json={"preset": "anthropic"})
    assert client.post("/api/hub/new", json=body).status_code == 202
    job = _wait_job(client)
    assert job["error_code"] == "auth", job
    assert job["max_sec"] == 30 and job["elapsed"] >= 0
    states = {s["key"]: s["state"] for s in job["stages"]}
    assert states == {"inspect": "done", "transcribe": "done", "scenes": "done", "plan": "failed", "render": "todo"}

    assert client.post("/api/hub/retry", json={"planner": "auto"}).status_code == 202
    job = _wait_job(client)
    assert job["error"] is None and calls == {"transcribe": 1, "render": 1}
    item = job["result"]["items"][0]
    assert item["clip_id"] == "c0" and item["too_long"] and item["seconds"] > 0
    card = next(p for p in client.get("/api/hub/state").json()["projects"] if p["id"] == job["result"]["id"])
    assert card["too_long"] == len(job["result"]["items"]) and card["failed"] == 0 and card["exported"] == 0


def test_job_can_be_cancelled_and_continued(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import threading

    from step_shorts import hub

    client, body, calls = _job_hub(monkeypatch, tmp_path)
    planning, go = threading.Event(), threading.Event()
    calls["fail"] = 1
    real = hub.propose_clips

    def plan(*a, **kw):
        planning.set()
        go.wait(20)
        if calls["fail"]:
            raise PlannerError("The model gave up.")  # still a cancelled job, not a failed one
        return real(*a, **kw)

    monkeypatch.setattr(hub, "propose_clips", plan)
    assert client.post("/api/hub/cancel").status_code == 400
    client.post("/api/hub/new", json={**body, "planner": "auto"})
    assert planning.wait(20)
    assert client.post("/api/hub/new", json=body).status_code == 409
    assert client.post("/api/hub/cancel").json()["ok"]
    go.set()
    job = _wait_job(client)
    assert job["cancelled"] and job["error"] is None and job["result"] is None and calls["render"] == 0
    calls["fail"] = 0
    client.post("/api/hub/retry", json={})
    assert _wait_job(client)["result"]["clips"] >= 1 and calls["transcribe"] == 1


def test_remove_undo_and_show_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from step_shorts import hub

    from .test_review_server import _fake_project

    shown: list[Path] = []
    monkeypatch.setattr(hub, "reveal_folder", shown.append)
    proj = _fake_project(tmp_path / "p", n=1)
    client, token = _hub(monkeypatch, tmp_path / "videos")
    client.get(f"/?token={token}")
    pid = client.post("/api/hub/open", json={"project_json_path": str(proj)}).json()["id"]
    assert client.post("/api/hub/reveal", json={"id": pid}).json()["ok"] and shown == [proj.parent]
    assert client.post("/api/hub/reveal", json={"id": "nope"}).status_code == 404
    client.post("/api/hub/forget", json={"id": pid})
    assert client.get("/api/hub/state").json()["projects"] == []
    client.post("/api/hub/open", json={"project_json_path": str(proj), "last_opened": 1234.5})
    assert client.get("/api/hub/state").json()["projects"][0]["last_opened"] == 1234.5  # keeps its place


def test_fonts_are_local_and_names_survive_upload(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, token = _hub(monkeypatch, tmp_path / "videos")
    font = client.get("/assets/geist.woff2")
    assert font.status_code == 200 and font.content[:4] == b"wOF2"
    assert client.get("/assets/nope.woff2", headers={"X-Studio-Token": token}).status_code == 404
    page = client.get(f"/?token={token}").text
    assert "/*BASE_" not in page and "googleapis" not in page
    r = client.post("/api/hub/upload", content=b"x", headers={"X-Filename": "B%C3%A9ton%20n%C2%B01.mp4"}).json()
    assert Path(r["path"]).name.startswith("Béton n")


def test_step_output_seconds_counts_every_speed() -> None:
    from step_shorts.review_server import step_output_sec

    assert step_output_sec({"start": 10, "end": 20, "speed": 2}) == pytest.approx(5)
    assert step_output_sec({"segments": [[0, 10], [20, 40, 4]]}) == pytest.approx(15)
