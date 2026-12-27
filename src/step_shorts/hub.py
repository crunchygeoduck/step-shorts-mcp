"""Studio Home: one local web app for all projects.

- `/`                       Studio Home: recent projects, New Project (pick/drop a video -> transcribe ->
                            plan clips with any AI model or an automatic split -> render), AI model settings
- `/p/<project id>/...`     the Review Studio for one project (review_server, mounted)
- `/manifest.webmanifest`, `/sw.js`, `/icons/*`   installable app (PWA) files
- `/api/hub/*`              Home API

It runs on a fixed local port (8765 by default) with a persistent per-user token kept in a cookie, so an
installed Studio app or a desktop shortcut always opens straight into it. Only one Studio runs per user.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route

from .brand import BrandProfile, load_brand_profile
from .media import Cancelled, VIDEO_EXTENSIONS, default_videos_dir, detect_scene_cuts, inspect_video, list_videos
from .planner import PlannerError, list_models, propose_clips, test_connection
from .render import DEFAULT_DURATION_LIMITS, RenderStyle, render_step_shorts
from .review_server import LoginCodes, _StudioGuard, create_review_app, quiet_connection_resets, step_output_sec
from .settings import (
    PROVIDER_PRESETS,
    ModelSettings,
    config_dir,
    forget_project,
    key_status,
    load_model_settings,
    recent_projects,
    remember_project,
    save_model_settings,
    set_api_key,
    studio_token,
)
from .transcribe import format_readable_transcript, transcribe_video
from .ui_assets import FONT_PATHS, asset_route, reveal_folder

DEFAULT_PORT = 8765
HUB_APP = "step-shorts-studio"
_PUBLIC_PATHS = ("/api/ping", "/manifest.webmanifest", "/sw.js", "/icons/icon-192.png", "/icons/icon-512.png",
                 "/icons/maskable-512.png", "/favicon.ico", *FONT_PATHS)


class JobCancelled(Exception):
    """The user cancelled the running New Project job."""


# ---------------------------------------------------------------- icons (drawn once, no binary assets in git)


def _draw_icon(size: int, maskable: bool = False):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (9, 9, 11, 255) if maskable else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(size * (0.18 if maskable else 0.06))
    d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=int(size * 0.2), fill=(15, 23, 42, 255))
    # vertical "short" frame with a play triangle
    fw, fh = int(size * 0.34), int(size * 0.56)
    fx, fy = (size - fw) // 2, (size - fh) // 2
    d.rounded_rectangle([fx, fy, fx + fw, fy + fh], radius=int(size * 0.05), fill=(245, 158, 11, 255))
    tri = int(size * 0.11)
    cx, cy = size // 2 + tri // 4, size // 2
    d.polygon([(cx - tri // 2, cy - tri), (cx - tri // 2, cy + tri), (cx + tri, cy)], fill=(15, 23, 42, 255))
    return img


_icon_cache: dict[str, bytes] = {}


def icon_bytes(name: str) -> bytes:
    if name not in _icon_cache:
        buf = io.BytesIO()
        if name == "favicon.ico":
            _draw_icon(256).save(buf, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
        else:
            size = 512 if "512" in name else 192
            _draw_icon(size, maskable=name.startswith("maskable")).save(buf, format="PNG")
        _icon_cache[name] = buf.getvalue()
    return _icon_cache[name]


def write_icon_file(name: str = "favicon.ico") -> Path:
    path = config_dir() / name
    path.write_bytes(icon_bytes(name))
    return path


MANIFEST = {
    "name": "Step Shorts Studio",
    "short_name": "Step Shorts",
    "description": "Turn long tutorial videos into short-form clips — locally.",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#0a0a0a",
    "theme_color": "#0a0a0a",
    "icons": [
        {"src": "/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": "/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": "/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ],
}

SERVICE_WORKER = """
// Step Shorts Studio: network-first. Everything is local, so nothing is cached; when the Studio server
// isn't running, the installed app shows how to start it instead of a browser error page.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    `<!doctype html><meta charset=utf-8><title>Step Shorts Studio</title>
     <body style="font-family:system-ui;background:#0a0a0a;color:#f4f4f5;padding:48px;line-height:1.6">
     <h2>The Studio isn't running</h2>
     <p>Start it with the <b>Step Shorts Studio</b> desktop shortcut, or run <code>step-shorts-cli studio</code>,
     then reload this window.</p></body>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } })));
});
"""


# ---------------------------------------------------------------- helpers


def style_from_brand(brand: BrandProfile) -> dict[str, Any]:
    return {
        "brand_name": brand.brand_name,
        "logo_path": brand.logo_path,
        "bg_color": brand.bg_color,
        "accent_color": brand.accent_color,
        "caption_fixes": brand.caption_fixes,
        "aspect": brand.aspect,
        "end_card_text": brand.end_card_text,
        "show_step_total": brand.show_step_total,
        "tighten_pauses_sec": brand.tighten_pauses_sec,
        "default_hashtags": brand.default_hashtags,
        "duration_limits": brand.duration_limits if brand.duration_limits is not None else dict(DEFAULT_DURATION_LIMITS),
        "target_platforms": brand.target_platforms,
        "custom_max_sec": brand.custom_max_sec,
    }


def _videos_dir(brand: BrandProfile) -> Path:
    return Path(brand.videos_dir).expanduser() if brand.videos_dir else default_videos_dir()


def _safe_filename(name: str) -> str:
    name = Path(name or "").name
    stem, ext = os.path.splitext(name)
    stem = re.sub(r"[^\w.\- ]+", "_", stem).strip(" .") or "video"
    return f"{stem[:120]}{ext.lower()}"


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for n in range(2, 1000):
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not cand.exists():
            return cand
    raise RuntimeError(f"Too many files named like {path.name}")


def _unique_project_dir(video: Path) -> Path:
    base = video.parent / f"{video.stem}_shorts"
    if not (base / "project.json").exists():
        return base
    for n in range(2, 100):
        cand = video.parent / f"{video.stem}_shorts_{n}"
        if not (cand / "project.json").exists():
            return cand
    raise RuntimeError("Too many projects for this video")


def _project_summary(pid: str, entry: dict[str, Any]) -> dict[str, Any]:
    path = Path(entry.get("path", ""))
    out: dict[str, Any] = {"id": pid, "path": str(path), "last_opened": entry.get("last_opened"), "exists": path.is_file()}
    if not path.is_file():
        return out
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out["exists"] = False
        return out
    steps = manifest.get("steps") or []
    rendered = manifest.get("rendered_clips") or []
    first_ok = next((r for r in rendered if r.get("short_path") and not r.get("error")), None)
    ready_dir = path.parent / "ready_to_upload"
    exported = sum(1 for _ in ready_dir.glob("*_short.mp4")) if ready_dir.is_dir() else 0
    out.update(
        {
            "title": Path(manifest.get("video_path") or path.parent.name).stem,
            "folder": path.parent.name,
            "clips": len(steps),
            "approved": sum(1 for s in steps if s.get("status") == "approved"),
            "failed": sum(1 for r in rendered if r.get("error") and not r.get("too_long")),
            "too_long": sum(1 for r in rendered if r.get("too_long")),
            "exported": exported,
            "source_duration_sec": manifest.get("source_duration_sec"),
            "aspect": (manifest.get("style") or {}).get("aspect", "9:16"),
            "modified": path.stat().st_mtime,
            "preview": Path(first_ok["short_path"]).name if first_ok else None,
        }
    )
    return out


def _discover_projects(brand: BrandProfile) -> None:
    """Register projects sitting next to videos in the videos folder (first run, or made by Claude/CLI)."""
    try:
        folder = _videos_dir(brand)
        known = {Path(e.get("path", "")).resolve() for e in recent_projects().values()}
        for proj in folder.glob("*_shorts*/project.json"):
            if proj.resolve() not in known:
                remember_project(proj, proj.stat().st_mtime)
    except OSError:
        pass


# ---------------------------------------------------------------- the app


def create_hub_app(token: str | None = None) -> Starlette:
    token = token or studio_token()
    login_codes = LoginCodes()
    project_apps: dict[str, Starlette] = {}
    apps_lock = threading.Lock()
    job_lock = threading.Lock()
    job: dict[str, Any] = {"running": False, "stage": "", "percent": 0.0, "message": "", "error": None, "result": None, "log": []}
    cancel = threading.Event()
    # What a failed/cancelled job already finished, so Retry can carry on from there.
    saved: dict[str, Any] = {}

    def _job_update(percent: float | None = None, message: str | None = None, stage: str | None = None) -> None:
        if cancel.is_set():
            raise JobCancelled
        with job_lock:
            if percent is not None:
                job["percent"] = round(max(job["percent"], min(100.0, percent)), 1)
            if message:
                job["message"] = message
                if not job["log"] or job["log"][-1] != message:
                    job["log"].append(message)
                    job["log"] = job["log"][-40:]
            if stage:
                job["stage"] = stage

    def _stage(key: str, state: str, detail: str = "") -> None:
        """Move one checklist row: todo -> active -> done (or failed)."""
        with job_lock:
            for row in job["stages"]:
                if row["key"] == key:
                    if state == "active":
                        row["started"] = time.time()
                    elif row.get("started"):
                        row["seconds"] = round(time.time() - row["started"], 1)
                    row.update(state=state, detail=detail)

    def _job_snapshot() -> dict[str, Any]:
        with job_lock:
            snap = json.loads(json.dumps(job, default=str))
        if snap.get("started_at"):
            snap["elapsed"] = round((snap.get("finished_at") or time.time()) - snap["started_at"], 1)
        return snap

    def _reset_job(req: dict[str, Any]) -> None:
        """Caller holds job_lock."""
        cancel.clear()
        job.clear()
        job.update({
            "id": f"{time.time():.3f}", "running": True, "stage": "start", "percent": 0.0, "message": "Starting", "error": None,
            "error_code": "", "cancelled": False, "result": None, "log": [], "stages": [], "started_at": time.time(),
            "finished_at": None, "video": Path(str(req["video_path"])).name, "aspect": req.get("aspect", "9:16"),
            "max_sec": None, "duration_sec": None, "auto_planner": req.get("planner") == "auto",
        })

    # ---- project dispatch (/p/<pid>/...)

    async def project_dispatch(scope: dict[str, Any], receive: Any, send: Any) -> None:
        pid = scope.get("path_params", {}).get("pid", "")
        entry = recent_projects().get(pid)
        if not entry or not Path(entry.get("path", "")).is_file():
            resp = HTMLResponse(
                "<!doctype html><meta charset=utf-8><body style='font-family:system-ui;background:#0a0a0a;color:#f4f4f5;padding:40px'>"
                "<h2>Project not found</h2><p>It may have been moved or deleted. <a style='color:#f59e0b' href='/'>Back to Studio Home</a></p>",
                status_code=404,
            )
            await resp(scope, receive, send)
            return
        with apps_lock:
            app = project_apps.get(pid)
            if app is None:
                app = create_review_app(entry["path"], token=token, base_path=f"/p/{pid}")
                project_apps[pid] = app
        await app(scope, receive, send)

    # ---- static / PWA

    async def home(_request: Request) -> HTMLResponse:
        from .hub_page import HOME_HTML
        from .ui_assets import build_page

        return HTMLResponse(build_page(HOME_HTML))

    async def manifest(_request: Request) -> Response:
        return Response(json.dumps(MANIFEST), media_type="application/manifest+json")

    async def service_worker(_request: Request) -> Response:
        return Response(SERVICE_WORKER, media_type="text/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    async def icon(request: Request) -> Response:
        name = request.path_params.get("name", "favicon.ico")
        if name not in ("icon-192.png", "icon-512.png", "maskable-512.png", "favicon.ico"):
            return Response(status_code=404)
        return Response(icon_bytes(name), media_type="image/x-icon" if name.endswith(".ico") else "image/png",
                        headers={"Cache-Control": "public, max-age=86400"})

    async def favicon(_request: Request) -> Response:
        return Response(icon_bytes("favicon.ico"), media_type="image/x-icon")

    async def ping(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "app": HUB_APP})

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "app": HUB_APP, "pid": os.getpid()})

    # ---- home API

    def _state() -> dict[str, Any]:
        brand = load_brand_profile(None)
        _discover_projects(brand)
        projects = [_project_summary(pid, e) for pid, e in recent_projects().items()]
        projects.sort(key=lambda p: (p.get("exists", False), p.get("last_opened") or 0), reverse=True)
        videos = list_videos(_videos_dir(brand), limit=40)
        style = style_from_brand(brand)
        settings = load_model_settings()
        return {
            "ok": True,
            "projects": projects,
            "videos": videos,
            "defaults": {k: style[k] for k in ("aspect", "target_platforms", "custom_max_sec", "duration_limits")},
            "brand_loaded_from": brand.loaded_from,
            "model": {**settings.model_dump(), "kind": settings.kind, **key_status(settings.preset)},
            "presets": PROVIDER_PRESETS,
            "job": _job_snapshot(),
        }

    async def state(_request: Request) -> JSONResponse:
        return JSONResponse(await run_in_threadpool(_state))

    async def _body(request: Request) -> dict[str, Any]:
        raw = await request.body()
        return json.loads(raw.decode("utf-8") or "{}") if raw else {}

    async def open_project(request: Request) -> JSONResponse:
        body = await _body(request)
        path = Path(str(body.get("project_json_path", ""))).expanduser()
        if path.is_dir():
            path = path / "project.json"
        if not path.is_file() or path.name != "project.json":
            return JSONResponse({"ok": False, "error": f"No project.json at {path}"}, status_code=400)
        when = body.get("last_opened")  # Undo of "Remove From List" keeps the project's place
        pid = remember_project(path, float(when) if isinstance(when, (int, float)) else time.time())
        return JSONResponse({"ok": True, "id": pid, "url": f"/p/{pid}/"})

    async def touch_project(request: Request) -> JSONResponse:
        pid = str((await _body(request)).get("id", ""))
        entry = recent_projects().get(pid)
        if entry:
            remember_project(entry["path"], time.time())
        return JSONResponse({"ok": bool(entry)})

    async def forget(request: Request) -> JSONResponse:
        pid = str((await _body(request)).get("id", ""))
        with apps_lock:
            project_apps.pop(pid, None)
        return JSONResponse({"ok": forget_project(pid)})

    async def upload(request: Request) -> JSONResponse:
        """Stream a dropped video file into the videos folder (no size limit, never overwrites)."""
        brand = load_brand_profile(None)
        name = _safe_filename(unquote(request.headers.get("x-filename", "")))
        if Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
            return JSONResponse({"ok": False, "error": f"Not a video file ({', '.join(sorted(VIDEO_EXTENSIONS))})"}, status_code=400)
        folder = _videos_dir(brand)
        folder.mkdir(parents=True, exist_ok=True)
        dest = _unique_path(folder / name)
        tmp = dest.with_name(dest.name + ".partial")
        size = 0
        try:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    fh.write(chunk)
                    size += len(chunk)
            if size == 0:
                raise ValueError("The upload was empty.")
            os.replace(tmp, dest)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            return JSONResponse({"ok": False, "error": f"Upload failed: {exc}"}, status_code=400)
        return JSONResponse({"ok": True, "path": str(dest), "size_mb": round(size / 1048576, 1)})

    # ---- model settings

    async def get_model_settings(_request: Request) -> JSONResponse:
        s = load_model_settings()
        return JSONResponse({"ok": True, **s.model_dump(), "kind": s.kind, **key_status(s.preset), "presets": PROVIDER_PRESETS})

    async def post_model_settings(request: Request) -> JSONResponse:
        body = await _body(request)
        current = load_model_settings()
        try:
            merged = ModelSettings(**{**current.model_dump(), **{k: v for k, v in body.items() if k in ModelSettings.model_fields}})
            save_model_settings(merged)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        stored = None
        if body.get("clear_api_key"):
            stored = await run_in_threadpool(set_api_key, merged.preset, None)
        elif body.get("api_key"):
            stored = await run_in_threadpool(set_api_key, merged.preset, str(body["api_key"]))
        return JSONResponse({"ok": True, **merged.model_dump(), "kind": merged.kind, "stored": stored, **key_status(merged.preset)})

    async def model_test(_request: Request) -> JSONResponse:
        started = time.perf_counter()
        try:
            res = await run_in_threadpool(test_connection, load_model_settings())
        except PlannerError as exc:
            return JSONResponse({"ok": False, "message": str(exc), "code": exc.code})
        return JSONResponse({**res, "ms": round((time.perf_counter() - started) * 1000)})

    async def models(_request: Request) -> JSONResponse:
        try:
            ids = await run_in_threadpool(list_models, load_model_settings())
        except PlannerError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse({"ok": True, "models": ids})

    # ---- new project job

    def _prepare(req: dict[str, Any], brand: BrandProfile) -> dict[str, Any]:
        """Everything up to planning (slow): inspect, optional speech cleanup, transcript and scene cuts."""
        video = Path(str(req["video_path"])).expanduser().resolve()
        _stage("inspect", "active")
        _job_update(1, f"Checking {video.name}", "inspect")
        meta = inspect_video(video)
        if not meta.get("has_audio"):
            raise ValueError("This video has no audio track, so there is nothing to transcribe.")
        duration = float(meta["duration_sec"])
        with job_lock:
            job["duration_sec"] = duration
        _stage("inspect", "done")

        active = video
        if brand.auto_clean_speech:
            from .speech_clean import clean_speech_video

            _stage("clean", "active")
            _job_update(3, "Cleaning speech audio", "clean")
            cleaned = clean_speech_video(video, strength=brand.speech_isolator_strength,
                                         speech_isolator_path=brand.speech_isolator_path)
            active = Path(cleaned["cleaned_video_path"])
            _stage("clean", "done")

        _stage("transcribe", "active")
        _job_update(5, "Transcribing (first run downloads the speech model)", "transcribe")
        with ThreadPoolExecutor(max_workers=1) as pool:
            # `cancel` stops this FFmpeg pass at once, so Cancel doesn't wait for the whole video to decode.
            cuts_future = pool.submit(detect_scene_cuts, active, cancel=cancel)

            def tprog(done: float, total: float, _msg: str) -> None:
                if total:
                    with job_lock:
                        job["transcribed_sec"] = round(done, 1)
                    _job_update(5 + 55 * done / total, f"Transcribing {done:.0f}/{total:.0f} s", "transcribe")

            transcript = transcribe_video(active, initial_prompt=brand.initial_prompt or None, progress_cb=tprog)
            _stage("transcribe", "done")
            _stage("scenes", "active")
            _job_update(61, "Finding scene cuts", "scenes")
            scene_cuts = cuts_future.result()
        _stage("scenes", "done")
        tpath = Path(transcript["transcript_json_path"])
        segments = json.loads(tpath.read_text(encoding="utf-8")).get("segments", [])
        return {"video": video, "active": active, "duration": duration, "tpath": tpath,
                "readable": format_readable_transcript(segments, scene_cuts=scene_cuts),
                "warnings": [transcript["warning"]] if transcript.get("warning") else []}

    def _run_new_project(req: dict[str, Any]) -> None:
        try:
            brand = load_brand_profile(None)
            stages = [("inspect", "Inspect Video"), *([("clean", "Clean Up Speech")] if brand.auto_clean_speech else []),
                      ("transcribe", "Transcribe"), ("scenes", "Find Scene Cuts"), ("plan", "Plan Clips"), ("render", "Render Clips")]
            with job_lock:
                job["stages"] = [{"key": k, "label": label, "state": "todo", "detail": ""} for k, label in stages]

            style = style_from_brand(brand)
            for key in ("aspect", "target_platforms", "custom_max_sec"):
                if key in req:
                    style[key] = req[key]
            parsed_style = RenderStyle(**style)  # validates the form's choices
            mx = parsed_style.max_duration()
            with job_lock:
                job["max_sec"] = mx[0] if mx else None

            if saved.get("prep"):  # retry: the transcript is already there
                prep = saved["prep"]
                with job_lock:
                    job["duration_sec"] = prep["duration"]
                for key, _ in stages:
                    if key not in ("plan", "render"):
                        _stage(key, "done", "Saved")
            else:
                prep = _prepare(req, brand)
                saved["prep"] = prep

            settings = load_model_settings()
            if req.get("planner") == "auto":
                settings = ModelSettings(preset="none")
            _stage("plan", "active")
            _job_update(64, "Planning clips", "plan")
            plan = propose_clips(
                prep["tpath"], prep["readable"], prep["duration"], settings,
                max_sec=mx[0] if mx else None,
                max_clips=int(req.get("max_clips") or 12),
                focus=str(req.get("focus") or "steps_and_tips"),
                instructions=str(req.get("instructions") or ""),
                progress=lambda m: _job_update(65, m, "plan"),
            )
            _stage("plan", "done")
            _stage("render", "active", f"0 of {len(plan['steps'])}")
            _job_update(72, f"Rendering {len(plan['steps'])} clips", "render")
            out_dir = _unique_project_dir(prep["video"])

            def rprog(done: float, total: float, msg: str) -> None:
                if total:
                    with job_lock:
                        job["stages"][-1]["detail"] = f"{done:.0f} of {total:.0f}"
                    _job_update(72 + 27 * done / total, msg, "render")

            result = render_step_shorts(
                prep["active"], plan["steps"], output_dir=out_dir, transcript_json_path=prep["tpath"],
                style=parsed_style, encoder="auto", progress_cb=rprog, cancel=cancel,
            )
            _stage("render", "done")
            pid = remember_project(result["project_json_path"], time.time())
            warnings = prep["warnings"] + plan["warnings"] + result.get("warnings", [])
            made = json.loads(Path(result["project_json_path"]).read_text(encoding="utf-8"))
            clips = [
                {"clip_id": st.get("clip_id"), "title": st["title"], "category": st["category"], "number": st["step_number"],
                 "seconds": rec.get("output_duration_sec") or step_output_sec(st),
                 "error": rec.get("error"), "too_long": bool(rec.get("too_long"))}
                for st, rec in zip(made["steps"], made["rendered_clips"])
            ]
            with job_lock:
                job["result"] = {
                    "id": pid, "url": f"/p/{pid}/", "clips": len(plan["steps"]), "failed": result.get("clips_failed", 0),
                    "planner": plan["planner"], "notes": plan["notes"], "warnings": warnings, "items": clips,
                    "project_json_path": result["project_json_path"],
                }
                job.update(percent=100.0, message=f"Done — {len(plan['steps'])} clips planned by {plan['planner']}", stage="done")
            saved.clear()
        except (JobCancelled, Cancelled):
            with job_lock:
                job.update(cancelled=True, message="Cancelled")
        except (PlannerError, ValueError, FileNotFoundError, RuntimeError) as exc:
            with job_lock:
                job.update(error=str(exc), error_code=getattr(exc, "code", ""))
        except Exception as exc:  # unexpected: keep the traceback tail for the log
            with job_lock:
                job["error"] = f"{type(exc).__name__}: {exc}"
                job["log"].append(traceback.format_exc()[-1500:])
        finally:
            with job_lock:
                if cancel.is_set() and job["error"]:  # the step being cancelled may end in an error of its own
                    job.update(cancelled=True, message="Cancelled", error=None, error_code="")
                for row in job["stages"]:
                    if row["state"] == "active":
                        row["state"] = "failed"
                job.update(running=False, finished_at=time.time())

    def _start_job(req: dict[str, Any], keep_saved: bool = False) -> JSONResponse:
        with job_lock:
            if job["running"]:
                return JSONResponse({"ok": False, "busy": True, "error": "A project is already being made."}, status_code=409)
            if not keep_saved:
                saved.clear()
            saved["req"] = req
            _reset_job(req)
        threading.Thread(target=_run_new_project, args=(req,), daemon=True, name="new-project").start()
        return JSONResponse({"ok": True}, status_code=202)

    async def new_project(request: Request) -> JSONResponse:
        body = await _body(request)
        video = Path(str(body.get("video_path", ""))).expanduser()
        if not video.is_file():
            return JSONResponse({"ok": False, "field": "video", "error": f"No video at {video}. Check the path, or drop the file instead."}, status_code=400)
        if video.suffix.lower() not in VIDEO_EXTENSIONS:
            return JSONResponse({"ok": False, "field": "video", "error": f"{video.name} isn't a supported video. Use MP4, MOV, MKV or similar."}, status_code=400)
        try:
            RenderStyle(**{k: body[k] for k in ("aspect", "target_platforms", "custom_max_sec") if k in body})
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return _start_job(body)

    async def retry_project(request: Request) -> JSONResponse:
        """Run the failed/cancelled job again, reusing its transcript. `{"planner": "auto"}` skips the AI model."""
        body = await _body(request)
        if not saved.get("req"):
            return JSONResponse({"ok": False, "error": "There's nothing to retry. Start a new project."}, status_code=400)
        req = dict(saved["req"])
        if body.get("planner") in ("auto", "model"):
            req["planner"] = body["planner"]
        return _start_job(req, keep_saved=True)

    async def cancel_job(_request: Request) -> JSONResponse:
        with job_lock:
            if not job["running"]:
                return JSONResponse({"ok": False, "error": "Nothing is running."}, status_code=400)
            job["message"] = "Cancelling…"
            cancel.set()
        return JSONResponse({"ok": True})

    async def reveal(request: Request) -> JSONResponse:
        """Open a known project's folder in the file manager."""
        entry = recent_projects().get(str((await _body(request)).get("id", "")))
        folder = Path(entry["path"]).parent if entry else None
        if folder is None or not folder.is_dir():
            return JSONResponse({"ok": False, "error": "That project folder no longer exists."}, status_code=404)
        await run_in_threadpool(reveal_folder, folder)
        return JSONResponse({"ok": True})

    async def job_status(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "job": _job_snapshot()})

    async def shutdown(request: Request) -> JSONResponse:
        server = getattr(request.app.state, "server", None)
        if server is not None:
            server.should_exit = True
        return JSONResponse({"ok": True})

    async def login_code(_request: Request) -> JSONResponse:
        """A one-time sign-in code for a link (`/?code=…`), so links never carry the long-lived token."""
        return JSONResponse({"ok": True, "code": login_codes.mint()})

    app = Starlette(
        routes=[
            Route("/", home),
            Route("/manifest.webmanifest", manifest),
            Route("/sw.js", service_worker),
            Route("/favicon.ico", favicon),
            Route("/icons/{name:str}", icon),
            Route("/api/ping", ping),
            Route("/api/health", health),
            Route("/api/hub/state", state),
            Route("/api/hub/open", open_project, methods=["POST"]),
            Route("/api/hub/touch", touch_project, methods=["POST"]),
            Route("/api/hub/forget", forget, methods=["POST"]),
            Route("/api/hub/upload", upload, methods=["POST"]),
            Route("/api/hub/model_settings", get_model_settings, methods=["GET"]),
            Route("/api/hub/model_settings", post_model_settings, methods=["POST"]),
            Route("/api/hub/model_test", model_test, methods=["POST"]),
            Route("/api/hub/models", models, methods=["GET"]),
            Route("/api/hub/new", new_project, methods=["POST"]),
            Route("/api/hub/retry", retry_project, methods=["POST"]),
            Route("/api/hub/cancel", cancel_job, methods=["POST"]),
            Route("/api/hub/reveal", reveal, methods=["POST"]),
            Route("/api/hub/job", job_status),
            asset_route(),
            Route("/api/hub/shutdown", shutdown, methods=["POST"]),
            Route("/api/hub/login_code", login_code, methods=["POST"]),
            Mount("/p/{pid}", app=project_dispatch),
        ]
    )
    app.state.token = token
    app.state.server = None
    app.add_middleware(_StudioGuard, token=token, public_paths=_PUBLIC_PATHS, login_codes=login_codes)
    return app


# ---------------------------------------------------------------- process management (CLI / MCP server)


def _state_file() -> Path:
    return config_dir() / "studio.json"


def _request(port: int, token: str, path: str, method: str = "GET", timeout: float = 2.0) -> dict[str, Any] | None:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", method=method,
        headers={"X-Studio-Token": token, "Content-Type": "application/json"},
        data=b"{}" if method == "POST" else None,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def running_studio() -> dict[str, Any] | None:
    """The recorded Studio if it is answering, else None."""
    try:
        state = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    health = _request(int(state.get("port", 0)), studio_token(), "/api/health")
    if health and health.get("app") == HUB_APP:
        return state
    return None


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        if _port_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def studio_url(port: int, path: str = "/") -> str:
    """Sign-in URL for the running Studio.

    Carries a one-time code (valid for two minutes, single use) that the Studio swaps for its cookie, so
    the long-lived token never appears in a link, a chat transcript or the browser history. Falls back to
    the token itself only for a Studio that predates sign-in codes.
    """
    minted = _request(port, studio_token(), "/api/hub/login_code", method="POST")
    if minted and minted.get("code"):
        return f"http://127.0.0.1:{port}{path}?code={minted['code']}"
    return f"http://127.0.0.1:{port}{path}?token={studio_token()}"


def ensure_studio(port: int | None = None, timeout: float = 25.0) -> dict[str, Any]:
    """Start the Studio in the background unless it's already running. Returns {port, pid, reused}."""
    existing = running_studio()
    if existing:
        return {**existing, "reused": True}
    try:
        last = json.loads(_state_file().read_text(encoding="utf-8")).get("port")
    except (OSError, ValueError):
        last = None
    chosen = _pick_port(int(port or last or DEFAULT_PORT))
    log_path = config_dir() / "studio.log"
    cmd = [sys.executable, "-m", "step_shorts.hub", "--port", str(chosen)]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(log_path, "w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=flags, start_new_session=os.name != "nt")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        health = _request(chosen, studio_token(), "/api/health", timeout=1.0)
        if health and health.get("app") == HUB_APP:
            return {"port": chosen, "pid": proc.pid, "reused": False}
        time.sleep(0.3)
    if proc.poll() is None:
        proc.kill()
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-1500:] if log_path.exists() else ""
    raise RuntimeError(f"Step Shorts Studio failed to start on port {chosen}.\n{tail}")


def open_studio(project_json_path: str | Path | None = None, port: int | None = None, open_browser: bool = True) -> dict[str, Any]:
    """Ensure the Studio runs; return (and optionally open) the URL of Home or of one project."""
    info = ensure_studio(port)
    path = "/"
    if project_json_path:
        proj = Path(project_json_path).expanduser().resolve()
        if proj.is_dir():
            proj = proj / "project.json"
        if not proj.is_file():
            raise FileNotFoundError(f"Project manifest not found: {proj}")
        path = f"/p/{remember_project(proj, time.time())}/"
    url = studio_url(int(info["port"]), path)
    if open_browser:
        webbrowser.open(url)
    return {"url": url, "port": info["port"], "pid": info.get("pid"), "reused": info.get("reused", False)}


def stop_studio() -> bool:
    state = running_studio()
    if not state:
        _state_file().unlink(missing_ok=True)
        return False
    _request(int(state["port"]), studio_token(), "/api/hub/shutdown", method="POST")
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and running_studio():
        time.sleep(0.2)
    return True


def run_studio(port: int = DEFAULT_PORT) -> None:
    """Serve the Studio (blocking) and record it in the per-user studio.json."""
    app = create_hub_app()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    app.state.server = server
    quiet_connection_resets()
    state = {"port": port, "pid": os.getpid(), "started": time.time()}
    _state_file().write_text(json.dumps(state), encoding="utf-8")
    print(f"Step Shorts Studio running at http://127.0.0.1:{port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.run()
    finally:
        try:
            if json.loads(_state_file().read_text(encoding="utf-8")).get("pid") == os.getpid():
                _state_file().unlink(missing_ok=True)
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------- desktop shortcut


def create_shortcuts() -> list[str]:
    """Desktop + Start-menu/app-menu launchers that open the Studio (starting it if needed)."""
    made: list[str] = []
    py = Path(sys.executable)
    if os.name == "nt":
        gui = py.with_name("step-shorts-studio.exe")
        pyw = py.with_name("pythonw.exe")
        target, args = (gui, "") if gui.exists() else ((pyw if pyw.exists() else py), "-m step_shorts.cli studio")
        ico = write_icon_file("favicon.ico")
        desktop = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
            capture_output=True, text=True,
        ).stdout.strip() or str(Path.home() / "Desktop")
        start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for folder in (Path(desktop), start_menu):
            if not folder.is_dir():
                continue
            lnk = folder / "Step Shorts Studio.lnk"
            ps = (
                "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SS_LNK);"
                "$s.TargetPath=$env:SS_TARGET;$s.Arguments=$env:SS_ARGS;"
                "$s.IconLocation=$env:SS_ICON;$s.Description='Step Shorts Studio';"
                "$s.WorkingDirectory=$env:USERPROFILE;$s.Save()"
            )
            env = dict(os.environ, SS_LNK=str(lnk), SS_TARGET=str(target), SS_ARGS=args, SS_ICON=str(ico))
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True)
            if res.returncode == 0:
                made.append(str(lnk))
    elif sys.platform == "darwin":
        cmd = Path.home() / "Desktop" / "Step Shorts Studio.command"
        cmd.write_text(f'#!/bin/sh\n"{py}" -m step_shorts.cli studio\n', encoding="utf-8")
        cmd.chmod(0o755)
        made.append(str(cmd))
    else:
        icon = write_icon_file("icon-512.png")
        entry = (
            "[Desktop Entry]\nType=Application\nName=Step Shorts Studio\n"
            f'Exec="{py}" -m step_shorts.cli studio\nIcon={icon}\nTerminal=false\nCategories=AudioVideo;Video;\n'
        )
        for folder in (Path.home() / ".local" / "share" / "applications", Path.home() / "Desktop"):
            if folder.is_dir():
                f = folder / "step-shorts-studio.desktop"
                f.write_text(entry, encoding="utf-8")
                f.chmod(0o755)
                made.append(str(f))
    return made


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Serve Step Shorts Studio (use `step-shorts-cli studio` to open it)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    run_studio(args.port)


if __name__ == "__main__":
    main()
