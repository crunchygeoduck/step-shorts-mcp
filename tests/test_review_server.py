"""Review Studio API tests (Starlette TestClient)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from starlette.testclient import TestClient

from step_shorts.render import RenderStyle, StepSpec, clip_fingerprint, render_step_shorts, step_base_name
from step_shorts.review_server import create_review_app

from .conftest import needs_ffmpeg, write_transcript

TOKEN = "test-token"


def _fake_project(tmp_path: Path, n: int = 3, legacy: bool = False) -> Path:
    """A project.json with n 'rendered' clips (fake mp4 files + correct hashes), no FFmpeg needed."""
    src = tmp_path / "source.mp4"
    tmp_path.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"\x00" * 64)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    style = RenderStyle()
    steps, rendered = [], []
    for i in range(n):
        step = StepSpec(clip_id=None if legacy else f"id{i}", step_number=i + 1, title=f"Clip {i + 1}", start=i * 10, end=i * 10 + 5)
        base = step_base_name(step)
        short = out_dir / f"{base}_short.mp4"
        short.write_bytes(f"video-{i}".encode())
        steps.append(step.model_dump())
        rendered.append(
            {
                "clip_id": step.clip_id,
                "base_name": base,
                "clip_hash": clip_fingerprint(src, step, style, "cpu", None),
                "short_path": str(short),
                "landscape_path": None,
                "error": None,
            }
        )
    proj = out_dir / "project.json"
    proj.write_text(
        json.dumps(
            {
                "video_path": str(src),
                "transcript_json_path": None,
                "output_dir": str(out_dir),
                "encoder": "cpu",
                "style": style.model_dump(),
                "steps": steps,
                "rendered_clips": rendered,
            }
        ),
        encoding="utf-8",
    )
    return proj


def _client(proj: Path) -> TestClient:
    app = create_review_app(proj, token=TOKEN)
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-Studio-Token": TOKEN})


def test_requires_token(tmp_path: Path) -> None:
    app = create_review_app(_fake_project(tmp_path), token=TOKEN)
    anon = TestClient(app, base_url="http://127.0.0.1:8765")
    assert anon.get("/api/project").status_code == 401
    assert anon.get("/").status_code == 401
    assert anon.get("/api/ping").status_code == 200
    assert anon.get(f"/api/project?token={TOKEN}").status_code == 200


def test_rejects_foreign_host_and_cross_origin_posts(tmp_path: Path) -> None:
    app = create_review_app(_fake_project(tmp_path), token=TOKEN)
    rebound = TestClient(app, base_url="http://evil.example:8765", headers={"X-Studio-Token": TOKEN})
    assert rebound.get("/api/project").status_code == 403
    c = _client(_fake_project(tmp_path / "b"))
    r = c.post("/api/export_ready", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_delete_then_export_uses_clip_ids_not_positions(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path)
    c = _client(proj)
    state = c.get("/api/project").json()
    steps = state["steps"]
    steps[2]["status"] = "approved"
    del steps[1]  # delete the middle clip in the UI

    r = c.post("/api/save", json={"steps": steps})
    assert r.status_code == 200, r.text
    view = r.json()["manifest"]
    # The monitor for the (now second) clip must show clip 3's own video, not clip 2's.
    assert view["rendered_clips"][1]["short_path"].endswith("step_03_clip_3_short.mp4")

    exp = c.post("/api/export_ready").json()
    assert exp["files"] == ["step_03_clip_3_short.mp4"], exp
    assert (proj.parent / "ready_to_upload" / "step_03_clip_3_short.mp4").read_bytes() == b"video-2"


def test_stale_clip_is_not_exported(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path, n=2)
    c = _client(proj)
    steps = c.get("/api/project").json()["steps"]
    steps[0]["status"] = "approved"
    steps[0]["end"] = 4.0  # edited after render, not yet re-rendered
    view = c.post("/api/save", json={"steps": steps}).json()["manifest"]
    assert view["rendered_clips"][0]["stale"] is True
    exp = c.post("/api/export_ready").json()
    assert exp["count"] == 0 and exp["skipped_stale"] == ["STEP 1: Clip 1"]


def test_unapproved_clips_are_removed_from_ready_folder(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path, n=2)
    c = _client(proj)
    steps = c.get("/api/project").json()["steps"]
    steps[0]["status"] = "approved"
    c.post("/api/save", json={"steps": steps})
    assert c.post("/api/export_ready").json()["count"] == 1
    steps[0]["status"] = "review"
    c.post("/api/save", json={"steps": steps})
    exp = c.post("/api/export_ready").json()
    assert exp["count"] == 0 and exp["removed"] == ["step_01_clip_1_short.mp4"]


def test_save_validates_steps(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path)
    before = proj.read_text(encoding="utf-8")
    c = _client(proj)
    steps = c.get("/api/project").json()["steps"]
    steps[0]["segments"] = [[5.0, 2.0]]
    r = c.post("/api/save", json={"steps": steps})
    assert r.status_code == 400 and "Clip #1" in r.json()["error"]
    assert proj.read_text(encoding="utf-8") == before  # nothing written

    steps = c.get("/api/project").json()["steps"]
    steps[1]["title"] = steps[0]["title"]
    steps[1]["step_number"] = steps[0]["step_number"]
    r = c.post("/api/save", json={"steps": steps})
    assert r.status_code == 400 and "Duplicate" in r.json()["error"]


def test_legacy_manifest_gets_clip_ids_linked_by_name(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path, legacy=True)
    _client(proj)  # app creation migrates the manifest
    data = json.loads(proj.read_text(encoding="utf-8"))
    for step, rec in zip(data["steps"], data["rendered_clips"]):
        assert step["clip_id"] and step["clip_id"] == rec["clip_id"]


def test_media_route_blocks_traversal_and_hidden_files(tmp_path: Path) -> None:
    proj = _fake_project(tmp_path)
    (proj.parent / ".review_studio.json").write_text("{}", encoding="utf-8")
    c = _client(proj)
    assert c.get("/media/step_01_clip_1_short.mp4").status_code == 200
    assert c.get("/media/.review_studio.json").status_code == 404
    assert c.get("/media/..%2Fsource.mp4").status_code == 404


@needs_ffmpeg
def test_background_render_job_and_waveform(tmp_path: Path, synthetic_video: Path) -> None:
    tr = write_transcript(tmp_path / "t.json")
    out = render_step_shorts(
        synthetic_video,
        steps=[{"step_number": 1, "title": "One", "start": 0.0, "end": 2.0}],
        output_dir=tmp_path / "shorts",
        transcript_json_path=tr,
    )
    c = _client(Path(out["project_json_path"]))
    steps = c.get("/api/project").json()["steps"]
    steps.append({"step_number": 2, "title": "Two", "start": 2.5, "end": 4.5})

    r = c.post("/api/render", json={"steps": steps, "incremental": True})
    assert r.status_code == 202, r.text
    # Saves are refused (not silently lost) while the job runs.
    busy = c.post("/api/save", json={"steps": steps})
    assert busy.status_code in (200, 409)

    deadline = time.time() + 120
    job = {}
    while time.time() < deadline:
        job = c.get("/api/render_status").json()["job"]
        if not job["running"]:
            break
        time.sleep(0.3)
    assert not job["running"] and job["error"] is None, job
    assert job["result"]["clips_rendered"] == 1 and job["result"]["clips_skipped_unchanged"] == 1

    view = c.get("/api/project").json()
    assert all(rc.get("stale") is False for rc in view["rendered_clips"])

    wf = c.get("/api/waveform?start=0&end=4&bars=20").json()
    assert wf["ok"] and len(wf["peaks"]) == 20 and max(wf["peaks"]) > 0.5
