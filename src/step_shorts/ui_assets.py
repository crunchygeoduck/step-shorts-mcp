"""Look and behaviour shared by Studio Home and the Review Studio: design tokens, controls, dialogs, toasts, font.

Follows https://vercel.com/design/guidelines. Everything is served locally, so the Studio makes no outside requests.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

_FONTS = {"geist.woff2": "Geist-latin.woff2", "geist-mono.woff2": "GeistMono-latin.woff2"}
FONT_PATHS = tuple(f"/assets/{name}" for name in _FONTS)  # public: no project data


async def _font(request: Request) -> Response:
    file = _FONTS.get(request.path_params["name"])
    if not file:
        return Response(status_code=404)
    return FileResponse(Path(__file__).parent / "fonts" / file, media_type="font/woff2",
                        headers={"Cache-Control": "public, max-age=604800"})


def asset_route() -> Route:
    return Route("/assets/{name:str}", _font)


def reveal_folder(path: Path) -> None:
    """Open a folder in the desktop's file manager."""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


BASE_CSS = r"""
@font-face { font-family:"Geist"; src:url("/assets/geist.woff2") format("woff2"); font-weight:400 700; font-display:swap; }
@font-face { font-family:"Geist Mono"; src:url("/assets/geist-mono.woff2") format("woff2"); font-weight:400 600; font-display:swap; }
:root { color-scheme:dark; --bg:#0a0a0a; --panel:#111; --raised:#1f1f1f; --line:rgba(255,255,255,.1); --line2:rgba(255,255,255,.18);
  --text:#ededed; --muted:#a1a1a1; --amber:#f5a524; --green:#45d483; --blue:#52a8ff; --red:#ff6166; --redtext:#ff8a8a; }
*,*::before,*::after { box-sizing:border-box; }
html { -webkit-tap-highlight-color:rgba(255,255,255,.08); }
@media (pointer:fine) { html { overscroll-behavior:none; } }
body { margin:0; background:var(--bg); color:var(--text); font:14px/1.5 Geist,system-ui,-apple-system,"Segoe UI",sans-serif; }
h1,h2,h3,p { margin:0; }
h1,h2,h3 { font-weight:600; text-wrap:balance; }
a { color:inherit; }
.mono,.num,input[inputmode] { font-variant-numeric:tabular-nums; }
.mono { font-family:"Geist Mono",ui-monospace,Consolas,monospace; }
.muted { color:var(--muted); }
.small { font-size:13px; }
.hidden,[hidden] { display:none !important; }
.sr { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
.skip { position:fixed; left:16px; top:-60px; z-index:100; background:var(--text); color:#0a0a0a; padding:10px 14px; border-radius:6px; font-weight:500; text-decoration:none; }
.skip:focus { top:12px; }
:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
main:focus { outline:none; }

button,.btn { font:inherit; font-weight:500; min-height:36px; padding:0 14px; border-radius:6px; border:1px solid var(--line2); background:transparent; color:var(--text);
  cursor:pointer; display:inline-flex; align-items:center; justify-content:center; gap:8px; white-space:nowrap; text-decoration:none; touch-action:manipulation; transition:background-color .12s,border-color .12s; }
button:hover,.btn:hover { background:rgba(255,255,255,.07); border-color:rgba(255,255,255,.32); }
button:active,.btn:active { background:rgba(255,255,255,.12); }
button.primary,.btn.primary { background:var(--text); color:#0a0a0a; border-color:var(--text); font-weight:600; }
button.primary:hover,.btn.primary:hover { background:#fff; border-color:#fff; }
button.ghost { border-color:transparent; }
button.danger { color:var(--redtext); border-color:transparent; }
button.danger:hover { background:rgba(255,97,102,.12); }
button.icon { width:32px; min-height:32px; padding:0; }
button.big,.btn.big { min-height:44px; border-radius:8px; }
button:disabled { opacity:.6; cursor:default; }
button svg,.btn svg { flex:none; }
kbd { font:500 11px/1 "Geist Mono",ui-monospace,monospace; border:1px solid rgba(127,127,127,.6); border-radius:4px; padding:3px 5px; }
.primary kbd { color:#525252; }

.field { display:flex; flex-direction:column; gap:6px; min-width:0; }
.field > label, .label, legend { font-size:13px; color:var(--muted); padding:0; }
fieldset { border:0; margin:0; padding:0; min-width:0; }
legend { margin-bottom:6px; }
input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]),select,textarea { font:inherit; width:100%; min-height:40px; padding:0 12px; border-radius:6px;
  background-color:var(--bg); color:var(--text); border:1px solid var(--line2); }
input.mono { font-family:"Geist Mono",ui-monospace,monospace !important; font-size:13px !important; }
textarea { padding:9px 12px !important; resize:vertical; line-height:1.45; }
input:hover:not(:disabled),select:hover,textarea:hover { border-color:rgba(255,255,255,.32); }
input:disabled { opacity:.5; }
::placeholder { color:#8a8a8a; opacity:1; }
input[type=checkbox],input[type=radio] { accent-color:var(--amber); width:16px; height:16px; margin:0; flex:none; }
input[type=range] { width:100%; accent-color:var(--amber); height:24px; margin:0; }
.error { color:var(--redtext); font-size:13px; }
@media (max-width:700px) { input:not([type=checkbox]):not([type=radio]),select,textarea { font-size:16px !important; } button,.btn { min-height:44px; } button.icon { width:44px; } }

.seg { display:grid; grid-auto-flow:column; grid-auto-columns:minmax(0,1fr); gap:3px; padding:3px; border-radius:8px; border:1px solid var(--line); background:var(--bg); }
.seg label,.seg button { min-height:34px; display:flex; align-items:center; justify-content:center; border-radius:6px; border:0; color:var(--muted); cursor:pointer; padding:0 10px; font-weight:400; }
.seg label:hover,.seg button:hover { color:var(--text); background:rgba(255,255,255,.05); }
.seg input { position:absolute; opacity:0; pointer-events:none; }
.seg label:has(:checked),.seg [aria-selected=true],.seg [aria-pressed=true] { background:#2a2a2a; color:var(--text); font-weight:500; }
.seg label:has(:focus-visible) { outline:2px solid var(--blue); outline-offset:1px; }
.chips { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:8px; }
.chip { min-height:44px; display:flex; align-items:center; gap:8px; padding:0 10px; font-size:13px; border-radius:8px; border:1px solid var(--line2); cursor:pointer; }
.chip:hover { border-color:rgba(255,255,255,.32); }
.chip:has(:checked) { border-color:var(--amber); background:rgba(245,165,36,.08); }
.chip .end { margin-left:auto; color:var(--muted); font-size:12px; }

.pill { display:inline-flex; align-items:center; gap:6px; font-size:13px; line-height:20px; border:1px solid currentColor; border-radius:999px; padding:1px 9px; white-space:nowrap; }
.pill span { color:var(--text); }
.pill::before { content:""; width:8px; height:8px; border-radius:50%; background:currentColor; }
.t-green { color:var(--green); } .t-amber { color:var(--amber); } .t-red { color:var(--red); } .t-blue { color:var(--blue); } .t-grey { color:var(--muted); }
.note { padding:12px; border-radius:8px; border:1px solid var(--line2); background:rgba(255,255,255,.03); display:flex; gap:10px; font-size:13px; overflow-wrap:anywhere; }
.note > div { min-width:0; display:flex; flex-direction:column; gap:4px; align-items:flex-start; }
.note > svg { flex:none; margin-top:2px; }
.note strong { font-size:14px; font-weight:600; }
.note.ok { background:rgba(69,212,131,.08); border-color:rgba(69,212,131,.28); } .note.ok > svg { color:var(--green); }
.note.warn { background:rgba(245,165,36,.08); border-color:rgba(245,165,36,.35); } .note.warn > svg { color:var(--amber); }
.note.err { background:rgba(255,97,102,.08); border-color:rgba(255,97,102,.35); } .note.err > svg { color:var(--red); }
.meter { height:6px; border-radius:999px; background:#262626; overflow:hidden; }
.meter > div { height:100%; width:100%; background:var(--blue); transform-origin:left; transform:scaleX(0); transition:transform .3s; }
.spin { animation:spin .8s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }

dialog { width:min(560px,calc(100vw - 32px)); max-height:calc(100vh - 48px); padding:0; border:1px solid var(--line2); border-radius:12px; background:var(--panel); color:var(--text);
  box-shadow:0 2px 4px rgba(0,0,0,.4),0 24px 64px rgba(0,0,0,.6); overscroll-behavior:contain; }
dialog::backdrop { background:rgba(0,0,0,.65); }
.dlg { display:flex; flex-direction:column; gap:16px; padding:20px; }
.dlg h2 { font-size:18px; }
.dlg-foot { display:flex; flex-wrap:wrap; gap:8px; justify-content:flex-end; }
#toast { position:fixed; left:50%; bottom:24px; transform:translateX(-50%); z-index:90; max-width:min(680px,calc(100vw - 32px)); }
#toast .card { display:flex; align-items:center; gap:14px; padding:10px 10px 10px 16px; min-height:52px; border-radius:10px; background:var(--raised); border:1px solid var(--line2);
  box-shadow:0 2px 4px rgba(0,0,0,.4),0 12px 32px rgba(0,0,0,.5); overflow-wrap:anywhere; }
@media (prefers-reduced-motion:reduce) { *,*::before,*::after { transition:none !important; } .spin { animation-duration:3s; } }
"""

BASE_JS = r"""
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const svg = (d, size = 16, w = 1.6) => `<svg width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICON = {
  check: svg('<path d="M3 8.5 6.5 12 13 4.5"/>', 16, 2), cross: svg('<path d="m4 4 8 8M12 4l-8 8"/>', 16, 1.8),
  warn: svg('<path d="M8 1.8 15 14H1z"/><path d="M8 6v3.5M8 11.6v.1"/>'), info: svg('<circle cx="8" cy="8" r="6.5"/><path d="M8 4.5V9M8 11.4v.1"/>'),
  todo: svg('<circle cx="8" cy="8" r="6" stroke-dasharray="3 3"/>', 16, 1.5), spin: svg('<path d="M8 1.5A6.5 6.5 0 1 1 1.5 8"/>', 16, 2).replace("<svg ", '<svg class="spin" '),
};
const note = (kind, title, body) => `<div class="note ${kind}">${{ ok: ICON.check, warn: ICON.warn, err: ICON.info }[kind] || ICON.info}<div>${title ? `<strong>${title}</strong>` : ""}${body || ""}</div></div>`;
// 58 -> 0:58, 3725 -> 1:02:05
function clock(sec, tenths) {
  sec = Math.max(0, Number(sec) || 0); sec = tenths ? Math.round(sec * 10) / 10 : Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + (tenths ? s.toFixed(1).padStart(4, "0") : String(Math.floor(s)).padStart(2, "0"));
}
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

let toastTimer = null;
function toast(text, opts = {}) {  // opts: {kind: "err", action: "Undo", run: fn, ms}
  const box = $("toast");
  clearTimeout(toastTimer);
  box.innerHTML = `<div class="card">${opts.kind === "err" ? `<span style="color:var(--red);display:flex">${ICON.info}</span>` : ""}<span style="flex:1">${esc(text)}</span>${opts.action ? `<button class="primary" id="toastAct">${esc(opts.action)}</button>` : `<button class="icon ghost" id="toastAct" aria-label="Dismiss">${ICON.cross}</button>`}</div>`;
  $("toastAct").onclick = () => { box.innerHTML = ""; if (opts.run) opts.run(); };
  toastTimer = setTimeout(() => { box.innerHTML = ""; }, opts.ms || (opts.kind === "err" ? 9000 : opts.action ? 10000 : 4000));
}
// Native <dialog>: traps focus, closes on Esc and gives focus back.
function ask({ title, body, action, danger, keep }) {
  return new Promise(resolve => {
    const d = document.createElement("dialog");
    d.setAttribute("aria-labelledby", "askTitle");
    d.innerHTML = `<form method="dialog" class="dlg"><h2 id="askTitle">${esc(title)}</h2><p class="muted">${esc(body)}</p><div class="dlg-foot"><button value="">${esc(keep || "Cancel")}</button><button value="yes" class="${danger ? "danger" : "primary"}">${esc(action)}</button></div></form>`;
    d.addEventListener("close", () => { d.remove(); resolve(d.returnValue === "yes"); });
    document.body.append(d); d.showModal();
  });
}
// Keep a button's label while it works: "Save" -> spinner + "Saving…"
async function busy(btn, label, fn) {
  if (btn.disabled) return;
  const html = btn.innerHTML; btn.disabled = true;
  const t = setTimeout(() => { btn.innerHTML = ICON.spin + esc(label); }, 150);
  try { return await fn(); } finally { clearTimeout(t); btn.innerHTML = html; btn.disabled = false; }
}
"""


def build_page(html: str) -> str:
    """Put the shared CSS/JS into a page."""
    return html.replace("/*BASE_CSS*/", BASE_CSS, 1).replace("/*BASE_JS*/", BASE_JS, 1)
