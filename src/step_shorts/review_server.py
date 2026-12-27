"""Interactive local Review Studio server (the page itself is in review_page.py).

Features:
- 3-pane workspace: clips grouped by status | preview + timeline | inspector (Clip, Transcript, Captions, Style)
- Persistent pipeline statuses ('review' | 'tweaking' | 'approved') with 1-click 'Approve & Next'
- Trim on the timeline (drag or keyboard) or by sentence, previewed on the source video before rendering
- Real audio waveforms for the source around each clip
- Background incremental re-render with live progress + 1-click Export Ready Folder (/api/export_ready)

Security: the server only answers requests for 127.0.0.1/localhost Host headers (DNS-rebinding guard),
rejects cross-origin POSTs, and requires a per-session token (``?token=`` or ``X-Studio-Token``) on every
route except ``/api/ping``, so other websites open in the browser cannot read or modify the project.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode

import numpy as np
import uvicorn
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from .publish import write_upload_kit
from .render import (
    RenderStyle,
    over_max_message,
    StepSpec,
    badge_totals,
    check_unique_base_names,
    clip_fingerprint,
    new_clip_id,
    render_condensed,
    render_project,
    resolve_project_paths,
    step_base_name,
)
from .review_page import STUDIO_HTML
from .media import run_process
from .subtitles import extract_plain_text_for_segments
from .ui_assets import FONT_PATHS, asset_route, build_page, reveal_folder

STATE_FILENAME = ".review_studio.json"
_ALLOWED_HOSTNAMES = {"127.0.0.1", "localhost", "[::1]", "::1"}
_READY_FILE_RE = re.compile(r".+_(short|web16x9)\.mp4$")
WAVEFORM_BUCKET_SEC = 0.05


def studio_state_path(project_json_path: str | Path) -> Path:
    """Where a running studio records its port/token/pid (next to project.json)."""
    return Path(project_json_path).expanduser().resolve().parent / STATE_FILENAME


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _step_segments(step: dict[str, Any]) -> list[list[float]]:
    segs = step.get("segments")
    if not segs and step.get("start") is not None and step.get("end") is not None:
        segs = [[float(step["start"]), float(step["end"])]]
    return [[float(seg[0]), float(seg[1])] for seg in (segs or [])]


def step_output_sec(step: dict[str, Any]) -> float:
    """Finished length of a manifest step, counting fast-forwarded segments and clip speed."""
    segs = step.get("segments") or [[step.get("start") or 0.0, step.get("end") or 0.0]]
    raw = sum(max(0.0, float(x[1]) - float(x[0])) / (float(x[2]) if len(x) > 2 and x[2] else 1.0) for x in segs)
    return round(raw / (float(step.get("speed") or 1.0)), 1)


def ensure_clip_ids(manifest: dict[str, Any]) -> bool:
    """Give every step (and its rendered record) a stable clip_id. Returns True if the manifest changed.

    Legacy manifests are linked by output base_name first, then by position.
    """
    changed = False
    steps = manifest.get("steps") or []
    rendered = manifest.get("rendered_clips") or []
    by_base = {r.get("base_name"): r for r in rendered if r.get("base_name")}
    for idx, step in enumerate(steps):
        if step.get("clip_id"):
            continue
        cid = new_clip_id()
        step["clip_id"] = cid
        changed = True
        rec = None
        try:
            rec = by_base.get(step_base_name(StepSpec(**step)))
        except (ValidationError, TypeError, ValueError):
            rec = None
        if rec is None and idx < len(rendered) and not rendered[idx].get("clip_id"):
            rec = rendered[idx]
        if rec is not None and not rec.get("clip_id"):
            rec["clip_id"] = cid
    return changed


def _project_paths(manifest: dict[str, Any], project_json_path: Path | None) -> tuple[Path, Path | None]:
    """Source video + transcript, following the project if its folder was moved (see resolve_project_paths)."""
    if project_json_path is not None:
        try:
            return resolve_project_paths(manifest, project_json_path)
        except ValueError:
            return Path(""), None
    t_raw = manifest.get("transcript_json_path")
    return Path(manifest.get("video_path") or ""), (Path(t_raw) if t_raw and Path(t_raw).exists() else None)


def _local_output(raw: str | None, out_dir: Path | None) -> str | None:
    """Rendered files live next to project.json; re-anchor stored absolute paths there (moved projects)."""
    if not raw or out_dir is None:
        return raw
    return str(out_dir / Path(raw).name)


def align_rendered_clips(manifest: dict[str, Any], project_json_path: Path | None = None) -> list[dict[str, Any]]:
    """Rendered record for each step, matched by clip_id (never by list position).

    Each entry gets `stale: True` when the step/style changed since that render (so the monitor shows an
    outdated video and Export skips it) — or `{}` when the step was never rendered.
    """
    rendered = manifest.get("rendered_clips") or []
    by_id = {r["clip_id"]: r for r in rendered if r.get("clip_id")}
    src, t_path = _project_paths(manifest, project_json_path)
    out_dir = project_json_path.parent if project_json_path is not None else None
    try:
        style = RenderStyle(**(manifest.get("style") or {}))
    except ValidationError:
        style = None
    encoder = manifest.get("encoder", "cpu")
    raw_steps = manifest.get("steps") or []
    totals: list[int | None] = [None] * len(raw_steps)
    if style is not None:
        try:
            totals = badge_totals([StepSpec(**st) for st in raw_steps], style)
        except (ValidationError, TypeError, ValueError):
            pass
    out: list[dict[str, Any]] = []
    for idx, step in enumerate(raw_steps):
        rec = by_id.get(step.get("clip_id") or "")
        if not rec:
            out.append({})
            continue
        rec = dict(rec)
        rec["short_path"] = _local_output(rec.get("short_path"), out_dir)
        rec["landscape_path"] = _local_output(rec.get("landscape_path"), out_dir)
        stale = True
        if style is not None and src.is_file() and rec.get("clip_hash"):
            try:
                stale = clip_fingerprint(src, StepSpec(**step), style, encoder, t_path, totals[idx]) != rec["clip_hash"]
            except (ValidationError, TypeError, ValueError):
                stale = True
        rec["stale"] = stale
        out.append(rec)
    return out


def _load_manifest_with_excerpts(project_json_path: Path) -> dict[str, Any]:
    manifest = _read_json(project_json_path)
    caption_fixes = (manifest.get("style") or {}).get("caption_fixes") or {}
    _, t_path = _project_paths(manifest, project_json_path)

    excerpts: list[str] = []
    for step in manifest.get("steps", []):
        if "status" not in step or step["status"] not in ("review", "tweaking", "approved"):
            step["status"] = "review"
        segs = _step_segments(step)
        if t_path and segs:
            excerpts.append(
                extract_plain_text_for_segments(t_path, [(s, e) for s, e in segs], caption_fixes=caption_fixes)
            )
        else:
            excerpts.append("")

    # The page indexes rendered_clips by step position, so hand it the clip_id-aligned view.
    manifest["rendered_clips"] = align_rendered_clips(manifest, project_json_path)
    manifest["excerpts"] = excerpts
    manifest["project_json_path"] = str(project_json_path)
    return manifest


def _validate_edit(body: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    """Validate a save/render payload and return the updated manifest (raises ValueError with a readable message)."""
    updated = dict(manifest)
    if "steps" in body:
        if not isinstance(body["steps"], list) or not body["steps"]:
            raise ValueError("Project must contain at least one clip.")
        parsed: list[StepSpec] = []
        for idx, raw in enumerate(body["steps"]):
            try:
                step = StepSpec(**raw)
            except ValidationError as exc:
                first = exc.errors()[0]
                loc = ".".join(str(x) for x in first.get("loc", ()))
                raise ValueError(f"Clip #{idx + 1}: {first.get('msg')}{f' ({loc})' if loc else ''}") from exc
            if not step.clip_id:
                step.clip_id = new_clip_id()
            parsed.append(step)
        check_unique_base_names(parsed)
        updated["steps"] = [s.model_dump() for s in parsed]
    if "style" in body:
        try:
            updated["style"] = RenderStyle(**(body["style"] or {})).model_dump()
        except ValidationError as exc:
            raise ValueError(f"Brand/caption settings: {exc.errors()[0].get('msg')}") from exc
    if "encoder" in body:
        if body["encoder"] not in ("cpu", "nvenc"):
            raise ValueError("Encoder must be 'cpu' or 'nvenc'.")
        updated["encoder"] = body["encoder"]
    return updated


class _Waveform:
    """Lazily computed peak envelope of the source audio (one value per 50 ms), cached on disk."""

    def __init__(self, video_path: Path, cache_dir: Path) -> None:
        self.video_path = video_path
        self.cache_dir = cache_dir
        self._peaks: np.ndarray | None = None
        self._lock = threading.Lock()

    def _cache_file(self) -> Path:
        st = self.video_path.stat()
        return self.cache_dir / f"waveform_{st.st_size}_{int(st.st_mtime)}.npy"

    def peaks(self) -> np.ndarray:
        with self._lock:
            if self._peaks is not None:
                return self._peaks
            cache = self._cache_file()
            if cache.exists():
                try:
                    cached = np.load(cache)
                except (OSError, ValueError):
                    cached = np.zeros(0)
                if cached.size:  # an empty file is a failed decode cached by an older version
                    self._peaks = cached
                    return cached
            rate = 2000
            try:
                proc = run_process(
                    ["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.video_path), "-vn", "-ac", "1", "-ar", str(rate),
                     "-f", "s16le", "-"],
                    text=False,
                )
                decoded = proc.returncode == 0
            except (OSError, RuntimeError):
                proc, decoded = None, False
            if not decoded or proc is None:
                # Don't remember a failed decode (in memory or on disk): the next request tries again.
                return np.zeros(0, dtype=np.float32)
            samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
            bucket = int(rate * WAVEFORM_BUCKET_SEC)
            n = len(samples) // bucket
            if n == 0:
                peaks = np.zeros(0, dtype=np.float32)
            else:
                peaks = np.abs(samples[: n * bucket].reshape(n, bucket)).max(axis=1)
                ref = float(np.percentile(peaks, 99)) or 1.0
                peaks = np.clip(peaks / ref, 0.0, 1.0).astype(np.float32)
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                np.save(cache, peaks)
            except OSError:
                pass  # read-only project folder: keep it in memory only
            self._peaks = peaks
            return peaks

    def window(self, start: float, end: float, bars: int) -> list[float]:
        peaks = self.peaks()
        if peaks.size == 0 or end <= start:
            return [0.0] * bars
        i0 = max(0, int(start / WAVEFORM_BUCKET_SEC))
        i1 = min(len(peaks), max(i0 + 1, int(end / WAVEFORM_BUCKET_SEC)))
        chunk = peaks[i0:i1]
        if chunk.size == 0:
            return [0.0] * bars
        edges = np.linspace(0, chunk.size, bars + 1).astype(int)
        return [round(float(chunk[a:max(a + 1, b)].max()), 3) for a, b in zip(edges[:-1], edges[1:])]


TOKEN_COOKIE = "step_shorts_token"


class LoginCodes:
    """Short-lived, single-use sign-in codes.

    A link that carries one (`?code=`) signs the browser in once; unlike the Studio token it is worthless
    afterwards, so it is safe in a chat transcript, a log or the browser history.
    """

    def __init__(self, ttl_sec: float = 120.0) -> None:
        self.ttl_sec = ttl_sec
        self._codes: dict[str, float] = {}
        self._lock = threading.Lock()

    def mint(self) -> str:
        now = time.monotonic()
        with self._lock:
            for old in [c for c, exp in self._codes.items() if exp < now]:
                del self._codes[old]
            code = secrets.token_urlsafe(18)
            self._codes[code] = now + self.ttl_sec
        return code

    def redeem(self, code: str) -> bool:
        with self._lock:
            expires = self._codes.pop(code, None)
        return expires is not None and expires >= time.monotonic()


class _StudioGuard:
    """ASGI middleware: Host allow-list, same-origin POSTs, and per-session token.

    The token may come from the `X-Studio-Token` header, a `?token=` query, or the `step_shorts_token`
    cookie. A valid `?token=` sets that cookie (HttpOnly, SameSite=Strict), so the token can be dropped from
    the address bar and an installed Studio app stays signed in.
    """

    def __init__(
        self,
        app: Any,
        token: str,
        public_paths: tuple[str, ...] = ("/api/ping",),
        login_codes: LoginCodes | None = None,
    ) -> None:
        self.app = app
        self.token = token
        self.public_paths = public_paths
        self.login_codes = login_codes

    def _cookie(self) -> bytes:
        return f"{TOKEN_COOKIE}={self.token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000".encode("latin-1")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = headers.get("host", "")
        hostname = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if hostname not in _ALLOWED_HOSTNAMES:
            await self._deny(scope, receive, send, 403, "Forbidden host")
            return
        origin = headers.get("origin")
        if scope.get("method") not in ("GET", "HEAD", "OPTIONS") and origin and origin != f"http://{host}":
            await self._deny(scope, receive, send, 403, "Cross-origin request blocked")
            return
        path = scope.get("path", "")
        root = scope.get("root_path", "")
        if root and path.startswith(root):  # mounted under the Studio hub (/p/<id>)
            path = path[len(root):] or "/"
        set_cookie = False
        if path not in self.public_paths:
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            code = (query.get("code") or [""])[0]
            if code and self.login_codes is not None and scope.get("method") == "GET" and self.login_codes.redeem(code):
                # One-time sign-in link: set the cookie and reload the same page without the code.
                rest = urlencode([(k, v) for k, vals in query.items() if k != "code" for v in vals])
                target = scope.get("path", "/") + (f"?{rest}" if rest else "")
                resp = Response(status_code=303, headers={"Location": target, "Cache-Control": "no-store"})
                resp.raw_headers.append((b"set-cookie", self._cookie()))
                await resp(scope, receive, send)
                return
            query_token = (query.get("token") or [""])[0]
            cookie_token = ""
            for part in headers.get("cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == TOKEN_COOKIE:
                    cookie_token = value
            supplied = headers.get("x-studio-token") or query_token or cookie_token
            # Bytes, not str: compare_digest raises on non-ASCII text, which would turn a bad token into a 500.
            if not secrets.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8")):
                await self._deny(scope, receive, send, 401, "Missing or invalid studio token")
                return
            set_cookie = bool(query_token) and query_token != cookie_token
        if not set_cookie:
            await self.app(scope, receive, send)
            return
        cookie = self._cookie()

        async def send_with_cookie(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message = dict(message)
                message["headers"] = [*message.get("headers", []), (b"set-cookie", cookie)]
            await send(message)

        await self.app(scope, receive, send_with_cookie)

    async def _deny(self, scope: dict[str, Any], receive: Any, send: Any, status: int, msg: str) -> None:
        path = scope.get("path", "")
        root = scope.get("root_path", "")
        if root and path.startswith(root):
            path = path[len(root):]
        if path.startswith(("/api/", "/media/")):
            resp: Response = JSONResponse({"ok": False, "error": msg}, status_code=status)
        else:
            resp = HTMLResponse(
                f"<!doctype html><meta charset=utf-8><title>Review Studio</title>"
                f"<body style='font-family:system-ui;background:#0a0a0a;color:#f4f4f5;padding:40px'>"
                f"<h2>{msg}</h2><p>Open the Review Studio using the full link printed by "
                f"<code>step-shorts-cli studio</code> or returned by <code>launch_review_ui</code> "
                f"(it ends in <code>?token=…</code>). After that, the Studio remembers you.</p></body>",
                status_code=status,
            )
        await resp(scope, receive, send)


def create_review_app(project_json_path: str | Path, token: str | None = None, base_path: str = "") -> Starlette:
    """Create the Starlette ASGI app bound to a specific project.json manifest.

    The returned app exposes `.state.token` (session token) and `.state.server` (set by run_review_server).
    `base_path` is the URL prefix when the app is mounted inside the Studio Home hub (e.g. "/p/<id>").
    """
    proj_path = Path(project_json_path).expanduser().resolve()
    if not proj_path.exists():
        raise FileNotFoundError(f"Project manifest not found: {proj_path}")
    out_dir = proj_path.parent
    token = token or secrets.token_urlsafe(18)
    manifest_lock = threading.Lock()
    job_lock = threading.Lock()
    job: dict[str, Any] = {"running": False, "done": 0, "total": 0, "message": "", "error": None, "result": None}
    waveforms: dict[str, _Waveform] = {}

    with manifest_lock:
        initial = _read_json(proj_path)
        if ensure_clip_ids(initial):
            _write_json_atomic(proj_path, initial)

    def _waveform() -> _Waveform | None:
        src, _ = _project_paths(_read_json(proj_path), proj_path)
        if not src.is_file():
            return None
        key = str(src)
        if key not in waveforms:
            waveforms[key] = _Waveform(src, out_dir / ".studio_cache")
        return waveforms[key]

    page = build_page(STUDIO_HTML).replace(
        "<head>",
        "<head><script>window.STUDIO_BASE = " + json.dumps(base_path) + ";</script>"
        + ('<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#0a0a0a">'
           '<link rel="icon" href="/icons/icon-192.png">' if base_path else ""),
        1,
    )

    async def index(_request: Request) -> HTMLResponse:
        return HTMLResponse(page)

    async def ping(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "app": "step-shorts-review-studio"})

    def health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "project_json_path": str(proj_path), "pid": os.getpid()})

    def get_project(_request: Request) -> JSONResponse:
        data = _load_manifest_with_excerpts(proj_path)
        data["render_job"] = _job_snapshot()
        return JSONResponse(data)

    def get_transcript(_request: Request) -> JSONResponse:
        _, t_path = _project_paths(_read_json(proj_path), proj_path)
        if t_path is None:
            return JSONResponse({"segments": []})
        data = _read_json(t_path)
        slim = [
            {"start": round(float(s["start"]), 2), "end": round(float(s["end"]), 2), "text": s.get("text", "").strip()}
            for s in data.get("segments", [])
            if s.get("text", "").strip()
        ]
        return JSONResponse({"segments": slim})

    def get_waveform(request: Request) -> JSONResponse:
        try:
            start = float(request.query_params.get("start", 0))
            end = float(request.query_params.get("end", 0))
            bars = max(4, min(400, int(request.query_params.get("bars", 60))))
        except ValueError:
            return JSONResponse({"ok": False, "error": "Invalid waveform window"}, status_code=400)
        wf = _waveform()
        if wf is None:
            return JSONResponse({"ok": False, "error": "Source video not found"}, status_code=404)
        return JSONResponse({"ok": True, "peaks": wf.window(start, end, bars)})

    def serve_source_video(_request: Request) -> FileResponse | JSONResponse:
        src, _ = _project_paths(_read_json(proj_path), proj_path)
        if not src.is_file():
            return JSONResponse({"ok": False, "error": "Source video not found"}, status_code=404)
        return FileResponse(src)

    def serve_media(request: Request) -> FileResponse | JSONResponse:
        filename = Path(request.path_params["filename"]).name
        file_path = (out_dir / filename).resolve()
        if file_path.parent != out_dir.resolve() or not file_path.is_file() or filename.startswith("."):
            return JSONResponse({"ok": False, "error": f"File not found: {filename}"}, status_code=404)
        return FileResponse(file_path)

    def _job_snapshot() -> dict[str, Any]:
        with job_lock:
            return {k: job[k] for k in ("running", "done", "total", "message", "error", "result")}

    def _apply_edit(body: dict[str, Any]) -> dict[str, Any]:
        with manifest_lock:
            manifest = _read_json(proj_path)
            updated = _validate_edit(body, manifest)
            _write_json_atomic(proj_path, updated)
        return _load_manifest_with_excerpts(proj_path)

    async def _json_body(request: Request) -> dict[str, Any]:
        raw = await request.body()
        if not raw:
            return {}
        if "application/json" not in request.headers.get("content-type", ""):
            raise ValueError("Expected application/json")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return body

    async def save_project(request: Request) -> JSONResponse:
        if _job_snapshot()["running"]:
            return JSONResponse({"ok": False, "busy": True, "error": "A render is in progress — changes will be saved when it finishes."}, status_code=409)
        try:
            body = await _json_body(request)
            manifest = await run_in_threadpool(_apply_edit, body)
        except (ValueError, json.JSONDecodeError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse({"ok": True, "manifest": manifest})

    def _run_render_job(incremental: bool) -> None:
        def progress(done: float, total: float, message: str) -> None:
            with job_lock:
                job.update(done=int(done), total=int(total), message=message)

        try:
            result = render_project(proj_path, incremental=incremental, progress_cb=progress)
            summary = {
                k: result[k]
                for k in (
                    "ok", "clips_total", "clips_rendered", "clips_skipped_unchanged", "clips_failed", "failed_clips",
                    "warnings", "snapped_edges", "removed_files", "tightened_pauses", "qa_issues",
                )
            }
            with job_lock:
                job.update(running=False, result=summary, error=None, message="Render finished")
        except Exception as exc:  # whole-batch failure (e.g. source video missing)
            with job_lock:
                job.update(running=False, error=f"{type(exc).__name__}: {exc}", message="Render failed")

    async def trigger_render(request: Request) -> JSONResponse:
        try:
            body = await _json_body(request)
        except (ValueError, json.JSONDecodeError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        with job_lock:
            if job["running"]:
                return JSONResponse({"ok": False, "busy": True, "error": "A render is already running."}, status_code=409)
            job.update(running=True, done=0, total=0, message="Starting render…", error=None, result=None)
        # From here on the job is marked running: every way out must either start the render thread or
        # clear the flag, or the Studio would answer "busy" to every save and render until restarted.
        try:
            await run_in_threadpool(_apply_edit, {k: v for k, v in body.items() if k in ("steps", "style", "encoder")})
            threading.Thread(
                target=_run_render_job, args=(bool(body.get("incremental", True)),), daemon=True, name="studio-render"
            ).start()
        except ValueError as exc:
            with job_lock:
                job.update(running=False, message="")
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        except BaseException as exc:
            with job_lock:
                job.update(running=False, message="")
            if not isinstance(exc, Exception):
                raise
            return JSONResponse(
                {"ok": False, "error": f"Couldn't save the project before rendering ({type(exc).__name__}: {exc}). Try again."},
                status_code=500,
            )
        return JSONResponse({"ok": True, "job": _job_snapshot()}, status_code=202)

    def render_status(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "job": _job_snapshot()})

    def _export_ready() -> dict[str, Any]:
        manifest = _read_json(proj_path)
        aligned = align_rendered_clips(manifest, proj_path)
        ready_dir = out_dir / "ready_to_upload"
        ready_dir.mkdir(parents=True, exist_ok=True)
        copied: list[str] = []
        stale: list[str] = []
        missing: list[str] = []
        too_long: list[str] = []
        try:
            style = RenderStyle(**(manifest.get("style") or {}))
        except ValidationError:
            style = RenderStyle()
        for step, clip in zip(manifest.get("steps", []), aligned):
            if step.get("status") != "approved":
                continue
            label = f"{'PRO TIP' if step.get('category') == 'tip' else 'STEP'} {step.get('step_number')}: {step.get('title')}"
            sp = Path(clip.get("short_path") or "")
            if clip and clip.get("too_long"):
                too_long.append(label)
                continue
            if not clip or clip.get("error") or not sp.is_file():
                missing.append(label)
                continue
            if clip.get("stale"):
                stale.append(label)
                continue
            if over_max_message(float(clip.get("output_duration_sec") or 0.0), style):
                too_long.append(label)
                continue
            shutil.copy2(sp, ready_dir / sp.name)
            copied.append(sp.name)
            lp = clip.get("landscape_path")
            if lp and Path(lp).is_file():
                shutil.copy2(Path(lp), ready_dir / Path(lp).name)
                copied.append(Path(lp).name)
        # Remove clips exported earlier that are no longer approved (only files this tool names).
        removed: list[str] = []
        for f in ready_dir.iterdir():
            if f.is_file() and _READY_FILE_RE.match(f.name) and f.name not in copied:
                f.unlink()
                removed.append(f.name)
        kit = write_upload_kit(
            out_dir, manifest.get("steps", []), aligned,
            default_hashtags=(manifest.get("style") or {}).get("default_hashtags") or [],
            only_approved=True, dest_dir=ready_dir,
        )
        shorts = [c for c in copied if c.endswith("_short.mp4")]
        return {
            "ok": True,
            "count": len(shorts),
            "ready_dir": str(ready_dir),
            "files": copied,
            "skipped_stale": stale,
            "skipped_missing": missing,
            "skipped_too_long": too_long,
            "removed": removed,
            "upload_kit_csv": kit["upload_kit_csv"],
        }

    def export_ready(_request: Request) -> JSONResponse:
        return JSONResponse(_export_ready())

    async def condensed(request: Request) -> JSONResponse:
        if _job_snapshot()["running"]:
            return JSONResponse({"ok": False, "busy": True, "error": "Wait for the render to finish."}, status_code=409)
        try:
            body = await _json_body(request)
            res = await run_in_threadpool(
                render_condensed, proj_path,
                bool(body.get("only_approved", True)), bool(body.get("include_tips", True)),
                "source" if body.get("order") == "source" else "project",
            )
        except (ValueError, RuntimeError, json.JSONDecodeError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return JSONResponse({"ok": True, **res, "file": Path(res["path"]).name})

    async def reveal(request: Request) -> JSONResponse:
        """Open the project folder (or its ready_to_upload folder) in the file manager."""
        try:
            body = await _json_body(request)
        except (ValueError, json.JSONDecodeError) as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        ready = out_dir / "ready_to_upload"
        await run_in_threadpool(reveal_folder, ready if body.get("ready") and ready.is_dir() else out_dir)
        return JSONResponse({"ok": True})

    async def shutdown(request: Request) -> JSONResponse:
        server = getattr(request.app.state, "server", None)
        if server is not None:
            server.should_exit = True
        return JSONResponse({"ok": True})

    app = Starlette(
        routes=[
            Route("/", index),
            Route("/api/ping", ping, methods=["GET"]),
            Route("/api/health", health, methods=["GET"]),
            Route("/api/project", get_project, methods=["GET"]),
            Route("/api/transcript", get_transcript, methods=["GET"]),
            Route("/api/waveform", get_waveform, methods=["GET"]),
            Route("/api/source_video", serve_source_video, methods=["GET"]),
            Route("/api/save", save_project, methods=["POST"]),
            Route("/api/render", trigger_render, methods=["POST"]),
            Route("/api/render_status", render_status, methods=["GET"]),
            Route("/api/export_ready", export_ready, methods=["POST"]),
            Route("/api/condensed", condensed, methods=["POST"]),
            Route("/api/reveal", reveal, methods=["POST"]),
            Route("/api/shutdown", shutdown, methods=["POST"]),
            asset_route(),
            Route("/media/{filename:str}", serve_media, methods=["GET"]),
        ]
    )
    app.state.token = token
    app.state.server = None
    app.add_middleware(_StudioGuard, token=token, public_paths=("/api/ping", *FONT_PATHS))
    return app


def quiet_connection_resets() -> None:
    """Browsers drop video requests on every seek; on Windows asyncio logs a traceback for each. Keep them out of the log."""
    logging.getLogger("asyncio").addFilter(
        lambda rec: not (rec.exc_info and isinstance(rec.exc_info[1], (ConnectionResetError, ConnectionAbortedError)))
    )


def studio_url(host: str, port: int, token: str) -> str:
    return f"http://{host}:{port}/?token={token}"


def run_review_server(
    project_json_path: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
    token: str | None = None,
) -> None:
    """Start the local Review Studio HTTP server (blocking) and record it in `.review_studio.json`."""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Review Studio only binds to localhost (127.0.0.1).")
    app = create_review_app(project_json_path, token=token)
    url = studio_url(host, port, app.state.token)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    app.state.server = server
    quiet_connection_resets()

    state_path = studio_state_path(project_json_path)
    state = {
        "port": port,
        "host": host,
        "token": app.state.token,
        "pid": os.getpid(),
        "project_json_path": str(Path(project_json_path).expanduser().resolve()),
        "url": url,
    }
    try:
        _write_json_atomic(state_path, state)
        if open_browser:
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        print(f"Step Shorts Review Studio running at {url} (Ctrl+C to stop)", flush=True)
        server.run()
    finally:
        try:
            current = _read_json(state_path)
            if current.get("pid") == os.getpid():
                state_path.unlink(missing_ok=True)
        except Exception:
            pass
