"""Review Studio page (served by review_server.py). Shared look and helpers come from ui_assets.py."""

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Review Studio · Step Shorts</title>
<style>
/*BASE_CSS*/
  .app { display:flex; flex-direction:column; height:100vh; }
  .top { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; padding:10px 20px; border-bottom:1px solid var(--line); }
  .top h1 { font-size:15px; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:420px; }
  .back { display:inline-flex; align-items:center; gap:6px; color:var(--muted); text-decoration:none; min-height:36px; padding:0 8px 0 0; }
  .back:hover { color:var(--text); }
  .grow { flex:1; }
  .work { flex:1; min-height:0; display:grid; grid-template-columns:280px minmax(0,1fr) 360px; }
  .pane { overflow-y:auto; overscroll-behavior:contain; min-height:0; }
  .bin { border-right:1px solid var(--line); padding:12px; display:flex; flex-direction:column; gap:16px; }
  .bin h2 { font-size:13px; font-weight:500; display:flex; align-items:center; gap:8px; padding:0 8px 6px; }
  .bin h2::before { content:""; width:8px; height:8px; border-radius:50%; background:currentColor; }
  .bin ul { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:2px; }
  .clip { display:flex; align-items:center; gap:10px; min-height:44px; padding:6px 8px; border-radius:8px; border:1px solid transparent; text-decoration:none; }
  .clip:hover { background:rgba(255,255,255,.05); }
  .clip[aria-current=true] { background:var(--raised); border-color:var(--line2); }
  .clip .n { width:22px; color:var(--muted); font-size:12px; }
  .clip .t { flex:1; min-width:0; }
  .clip .t > span { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .clip .f { font-size:12px; display:flex !important; align-items:center; gap:4px; }
  .clip .f svg { width:12px; height:12px; flex:none; }
  .clip .l { font-size:12px; color:var(--muted); }
  .bad { color:var(--redtext) !important; } .warnc { color:var(--amber); }

  .stage { padding:14px 20px 16px; display:flex; flex-direction:column; gap:12px; min-width:0; }
  .bar { display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
  .seg.auto { grid-auto-columns:auto; }
  #notes { display:flex; flex-direction:column; gap:8px; }
  .mon { flex:1 1 0; min-height:240px; display:flex; align-items:center; justify-content:center; position:relative; }
  .frame { position:relative; height:100%; max-width:100%; background:#000; border:1px solid var(--line2); border-radius:12px; overflow:hidden; }
  .frame video { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; }
  .frame .none { position:absolute; inset:0; padding:24px; display:flex; flex-direction:column; gap:12px; align-items:center; justify-content:center; text-align:center; color:var(--muted); }
  .zone { position:absolute; background:rgba(82,168,255,.14); border:0 dashed rgba(82,168,255,.7); pointer-events:none; }
  .transport { display:flex; align-items:center; justify-content:center; gap:6px; flex-wrap:wrap; }
  .transport .icon { width:36px; min-height:36px; }
  #playBtn { width:44px; min-height:44px; border-radius:50%; }
  .tl { position:relative; flex:none; height:64px; border-radius:8px; background:#141414; border:1px solid var(--line); overflow:hidden; touch-action:none; cursor:pointer; user-select:none; }
  #tlin { position:absolute; inset:0 10px; }
  .tl svg.wave { position:absolute; top:8px; height:46px; pointer-events:none; }
  .tl .s { position:absolute; top:5px; bottom:5px; border:1px solid var(--amber); border-radius:6px; background:rgba(245,165,36,.16); pointer-events:none; }
  .tl .s.on { background:rgba(245,165,36,.28); }
  .tl .s i { position:absolute; left:12px; top:2px; font:500 11px "Geist Mono",monospace; color:var(--amber); white-space:nowrap; }
  .tl .h { position:absolute; top:5px; bottom:5px; width:24px; min-height:0; padding:0; margin-left:-12px; border:0; background:none; cursor:ew-resize; z-index:2; }
  .tl .h::before { content:""; position:absolute; top:0; bottom:0; left:8px; width:8px; border-radius:3px; background:var(--amber); }
  .tl .h:hover::before, .tl .h:focus-visible::before { background:#ffd08a; }
  .tl .h:focus-visible { outline-offset:-2px; }
  .tl .p { position:absolute; top:0; bottom:0; width:2px; margin-left:-1px; background:var(--text); pointer-events:none; z-index:3; }
  .tl .gap { position:absolute; top:0; bottom:0; background:repeating-linear-gradient(135deg,#0a0a0a 0 5px,#222 5px 10px); border:solid var(--line); border-width:0 1px; pointer-events:none; }
  .keys { display:flex; flex-wrap:wrap; gap:6px 14px; font-size:12px; color:var(--muted); align-items:center; }
  .keys kbd { color:var(--text); }

  #toast { top:68px; bottom:auto; }  /* keep clear of the timeline */
  .insp { border-left:1px solid var(--line); padding:14px 16px 16px; display:flex; flex-direction:column; gap:16px; }
  .insp [role=tabpanel] { display:flex; flex-direction:column; gap:16px; outline-offset:4px; }
  .insp h3, .set h3 { font-size:13px; font-weight:500; color:var(--muted); }
  .two { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }
  .segrow { display:grid; grid-template-columns:20px minmax(0,1fr) minmax(0,1fr) 32px; gap:6px; align-items:center; }
  .segrow input { min-height:36px !important; padding:0 8px !important; }
  .segrow .n { font-size:12px; color:var(--muted); }
  .stack { display:flex; flex-direction:column; gap:8px; }
  .quote { font-size:13px; line-height:1.45; display:grid; grid-template-columns:52px minmax(0,1fr); gap:8px; }
  .tx { display:flex; flex-direction:column; gap:6px; }
  .tx > div { border:1px solid var(--line); border-radius:8px; padding:8px 10px; display:flex; flex-direction:column; gap:6px; }
  .tx > div.in { border-color:rgba(245,165,36,.6); background:rgba(245,165,36,.07); }
  .tx .acts { display:flex; flex-wrap:wrap; gap:4px; }
  .tx button { min-height:28px; padding:0 8px; font-size:12px; font-weight:400; }
  .tx .go { border:0; padding:0; text-align:left; white-space:normal; display:block; font-size:13px; min-height:24px; line-height:1.45; }
  .tx .go b { font:500 12px "Geist Mono",monospace; color:var(--amber); margin-right:6px; }
  details > summary { cursor:pointer; min-height:28px; line-height:28px; color:var(--muted); font-size:13px; }
  details[open] > div { margin-top:8px; }
  .foot { margin-top:auto; display:flex; gap:8px; padding-top:4px; }
  .set { width:min(760px,calc(100vw - 32px)); }
  .grid3 { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr)); gap:14px; }
  .check { display:flex; align-items:center; gap:10px; min-height:40px; cursor:pointer; }
  .plain { list-style:none; margin:0; padding:0; border:1px solid var(--line); border-radius:8px; max-height:280px; overflow:auto; overscroll-behavior:contain; }
  .plain li { display:flex; gap:10px; align-items:center; min-height:40px; padding:6px 12px; border-bottom:1px solid var(--line); }
  .plain li:last-child { border-bottom:0; }
  .plain li > span:first-child { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  @media (max-width:1180px) { .work { grid-template-columns:240px minmax(0,1fr) 320px; } }
  @media (max-width:980px) {
    .app { height:auto; min-height:100vh; } .work { display:flex; flex-direction:column; } .pane { overflow:visible; }
    .bin, .insp { border:0; border-bottom:1px solid var(--line); } .stage { order:-1; } .mon { flex:none; height:min(64vh,560px); } .top h1 { max-width:100%; }
  }
  @media (max-width:700px) { .transport .icon { width:44px; } .tl .h { width:44px; margin-left:-22px; } .tl .h::before { left:18px; } .tx button { min-height:44px; } .keys kbd, .keys .k { display:none; } }
</style>
</head>
<body>
<a class="skip" href="#stage">Skip to Preview</a>
<div class="app">
  <header class="top">
    <a class="back" id="homeLink" href="/" hidden><svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M10 3 5 8l5 5"/></svg>Projects</a>
    <h1 id="projTitle">Loading…</h1>
    <span class="muted small num" id="saveState" role="status"></span>
    <span class="grow"></span>
    <button class="ghost" id="maxBtn" onclick="openSettings('platforms')"></button>
    <button onclick="openSettings()">Project Settings…</button>
    <button id="renderBtn" onclick="renderChanged()">Render Changes</button>
    <button class="primary" id="exportBtn" onclick="openExport()">Export Clips…</button>
  </header>

  <div class="work">
    <nav class="pane bin" id="bin" aria-label="Clips"></nav>

    <main class="pane stage" id="stage" tabindex="-1">
      <div class="bar">
        <div class="seg auto" role="group" aria-label="Clip status" id="statusSeg"></div>
        <span class="grow"></span>
        <div class="seg auto" role="group" aria-label="Preview">
          <button id="viewRendered" onclick="setView('rendered')">Rendered</button>
          <button id="viewSource" onclick="setView('source')">Source</button>
        </div>
        <button id="approveBtn" onclick="approveNext()">Approve &amp; Next <kbd>A</kbd></button>
      </div>
      <div id="notes"></div>
      <div class="mon" id="mon"><div class="frame" id="frame">
        <video id="clipVideo" preload="metadata" playsinline aria-label="Rendered clip" onclick="togglePlay()"></video>
        <video id="srcVideo" preload="metadata" playsinline aria-label="Source video" onclick="togglePlay()" hidden></video>
        <div id="zones" aria-hidden="true"></div>
        <div class="none" id="noVideo" hidden></div>
      </div></div>
      <div class="transport">
        <button class="icon" aria-label="Back one frame" onclick="stepFrame(-1)"><svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M3 3h2v10H3zM14 3v10L6 8z"/></svg></button>
        <button class="primary" id="playBtn" aria-label="Play" onclick="togglePlay()"></button>
        <button class="icon" aria-label="Forward one frame" onclick="stepFrame(1)"><svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M11 3h2v10h-2zM2 3v10l8-5z"/></svg></button>
        <button class="icon ghost" id="muteBtn" onclick="toggleMute()"></button>
        <span class="mono" style="font-size:13px;min-width:126px;text-align:center"><span id="tNow">0:00.0</span><span class="muted"> / <span id="tEnd">0:00.0</span></span></span>
        <span class="mono muted" style="font-size:12px" id="tSrc"></span>
        <button class="ghost" id="zonesBtn" onclick="toggleZones()">Safe Zones</button>
        <button class="ghost" id="allBtn" onclick="previewAll()">Preview All</button>
      </div>
      <div class="tl" id="tl" role="group" aria-label="Timeline of the source video around this clip"></div>
      <div class="keys">
        <button onclick="setBound(0)" style="min-height:30px">Start Here <kbd>[</kbd></button><button onclick="setBound(1)" style="min-height:30px">End Here <kbd>]</kbd></button><button onclick="splitHere()" style="min-height:30px">Split <kbd>S</kbd></button>
        <span class="k"><kbd>Space</kbd> Play</span><span class="k"><kbd>←</kbd> <kbd>→</kbd> Seek</span><button class="ghost" onclick="openKeys()" style="min-height:30px">All Shortcuts <kbd>?</kbd></button>
      </div>
    </main>

    <aside class="pane insp" aria-label="Clip details">
      <div class="seg" role="tablist" aria-label="Clip details" id="tabs"></div>
      <div id="panel" role="tabpanel" tabindex="0" aria-labelledby="tab-clip"></div>
      <div class="foot"><button style="flex:1" onclick="renderChanged()">Render Changes</button><button class="danger" onclick="deleteClip()">Delete Clip</button></div>
    </aside>
  </div>
</div>

<dialog class="set" id="setDlg" aria-labelledby="setTitle"><form class="dlg" onsubmit="saveSettings(event)" novalidate>
  <h2 id="setTitle">Project Settings</h2>
  <p class="muted small" style="margin-top:-10px">These apply to every clip. Changed clips need a new render.</p>
  <fieldset id="platformsField"><legend>Target Platforms</legend><div class="chips" id="platforms"></div>
    <div id="customRow" style="display:flex;align-items:center;gap:8px;margin-top:10px"><label for="customMax" class="label">Custom Max</label><input class="mono" id="customMax" inputmode="numeric" autocomplete="off" style="width:84px;min-height:36px" oninput="maxNote()"><span class="muted small">seconds, empty for no limit</span></div>
    <p class="muted small" id="maxNote" style="margin-top:8px" aria-live="polite"></p></fieldset>
  <div class="grid3">
    <div class="field"><label for="aspect">Shape</label><select id="aspect"><option value="9:16">9:16, Shorts &amp; Reels</option><option value="4:5">4:5, Feed</option><option value="1:1">1:1, Square</option><option value="16:9">16:9, Wide</option></select></div>
    <div class="field"><label for="encoder">Rendering</label><select id="encoder"><option value="cpu">Processor, Best Quality</option><option value="nvenc">NVIDIA GPU, Faster</option></select></div>
    <div class="field"><label for="tightenPauses">Cut Pauses Longer Than (Seconds)</label><input class="mono" id="tightenPauses" inputmode="decimal" autocomplete="off" placeholder="0 keeps every pause…"></div>
    <div class="field"><label for="brandName">Brand Name</label><input id="brandName" autocomplete="off"></div>
    <div class="field"><label for="bgColor">Background Color</label><div style="display:flex;gap:8px"><input type="color" id="bgPick" aria-label="Pick background color" style="width:44px;padding:4px;flex:none" oninput="$('bgColor').value=this.value.toUpperCase()"><input class="mono" id="bgColor" autocomplete="off" spellcheck="false"></div></div>
    <div class="field"><label for="accentColor">Accent Color</label><div style="display:flex;gap:8px"><input type="color" id="accentPick" aria-label="Pick accent color" style="width:44px;padding:4px;flex:none" oninput="$('accentColor').value=this.value.toUpperCase()"><input class="mono" id="accentColor" autocomplete="off" spellcheck="false"></div></div>
  </div>
  <div class="field"><label for="endCardText">End Card Text</label><input id="endCardText" maxlength="60" autocomplete="off" placeholder="Full build on our channel…"></div>
  <label class="check"><input type="checkbox" id="showStepTotal">Show the total on badges, like “Step 3 of 11”</label>
  <p class="error" id="setErr" role="alert" hidden></p>
  <div class="dlg-foot"><button type="button" onclick="$('setDlg').close()">Cancel</button><button class="primary" id="setSave">Save Settings</button></div>
</form></dialog>
<dialog id="exportDlg" aria-labelledby="exportTitle"><div class="dlg" id="exportBody"></div></dialog>
<dialog id="keysDlg" aria-labelledby="keysTitle"><form method="dialog" class="dlg"><h2 id="keysTitle">Keyboard Shortcuts</h2><ul class="plain" id="keysList" style="max-height:none"></ul><div class="dlg-foot"><button class="primary">Done</button></div></form></dialog>
<div id="toast" role="status" aria-live="polite"></div>

<script>
/*BASE_JS*/
  const LANES = [["review", "Needs Review", "t-blue"], ["tweaking", "Editing", "t-amber"], ["approved", "Ready", "t-green"]];
  // Signed in by ?token= (which also sets a cookie) or by that cookie alone (installed Studio app).
  const BASE = window.STUDIO_BASE || "";
  const TOKEN = new URLSearchParams(location.search).get("token") || "";
  if ((TOKEN || /[?&]code=/.test(location.search)) && BASE) history.replaceState(null, "", location.pathname + location.hash);  // cookie is set; keep the token out of the address bar
  function api(path, opts = {}) {
    opts.headers = Object.assign({}, opts.headers || {}, TOKEN ? { "X-Studio-Token": TOKEN } : {});
    opts.credentials = "same-origin";
    return fetch(BASE + path, opts);
  }
  async function postJson(path, body) {
    let res, data = {};
    try { res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) }); } catch (e) { throw new Error("The Studio isn't answering. Start it again from the desktop shortcut."); }
    try { data = await res.json(); } catch (e) {}
    return { res, data };
  }
  function withToken(url) { return BASE + url + (TOKEN ? (url.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(TOKEN) : ""); }
  const fileName = p => (p || "").split(/[\\/]/).pop();
  const clipVid = $("clipVideo"), srcVid = $("srcVideo");

  let state = null, sel = 0, tab = "clip", activeSeg = 0, view = "rendered", transcript = [], showAllTx = false, playingAll = false;
  const step = () => state.steps[sel], rec = (i = sel) => (state.rendered_clips || [])[i] || {};

  function segsOf(s) {
    if (s.segments && s.segments.length) return s.segments.map(x => x.map(Number));
    if (s.start != null && s.end != null) return [[Number(s.start), Number(s.end)]];
    return [[0, 10]];
  }
  const segSpeed = x => Number(x[2]) || 1;
  const lenOf = s => segsOf(s).reduce((a, x) => a + Math.max(0, x[1] - x[0]) / segSpeed(x), 0) / (Number(s.speed) || 1);
  const label = s => (s.category === "tip" ? "Tip " : "Step ") + s.step_number;

  /* ---------- max length (mirrors RenderStyle.max_duration in render.py) ---------- */
  function maxOf(style) {
    const limits = style.duration_limits || {}; let best = null;
    for (const p of style.target_platforms || []) {
      const sec = p === "Custom" ? Number(style.custom_max_sec) || null : limits[p] != null ? Number(limits[p]) : null;
      if (sec && (!best || sec < best.sec)) best = { sec, name: p === "Custom" ? "your custom limit" : p };
    }
    return best;
  }
  const maxLen = () => maxOf(state.style || {});
  const isOver = s => { const m = maxLen(); return !!m && lenOf(s) > m.sec + 0.05; };

  /* ---------- edits: undo, autosave ---------- */
  const undo = []; let rev = 0, savedRev = 0, saveTimer = null, saving = false, savedAt = 0, saveError = "", touched = new Set(), renderJob = null;
  const snapshot = () => JSON.stringify({ steps: state.steps, rendered: state.rendered_clips, excerpts: state.excerpts, id: step().clip_id });
  function edit(fn, opts = {}) {  // opts: {keep: don't mark as editing, same: key — merge with the last undo step}
    const last = undo[undo.length - 1];
    if (!(opts.same && last && last.same === opts.same + step().clip_id && Date.now() - last.at < 1200)) undo.push({ data: snapshot(), at: Date.now(), same: opts.same && opts.same + step().clip_id });
    else last.at = Date.now();
    if (undo.length > 100) undo.shift();
    const s = step(); fn(s); touched.add(s.clip_id);
    if (!opts.keep) { s.status = "tweaking"; if (state.rendered_clips[sel] && rec().clip_hash) state.rendered_clips[sel].stale = true; }
    changed();
  }
  function changed() { rev++; saveError = ""; clearTimeout(saveTimer); saveTimer = setTimeout(save, 700); renderAll(); }
  function undoEdit() {
    const last = undo.pop(); if (!last) { toast("Nothing to undo."); return; }
    const d = JSON.parse(last.data); state.steps = d.steps; state.rendered_clips = d.rendered; state.excerpts = d.excerpts;
    sel = Math.max(0, state.steps.findIndex(s => s.clip_id === d.id)); d.steps.forEach(s => touched.add(s.clip_id)); setHash(); changed();
  }
  async function save() {
    clearTimeout(saveTimer);
    if (renderJob) { showSaved(); return false; }  // saved when the render ends
    if (saving) { saveTimer = setTimeout(save, 300); return false; }
    if (rev === savedRev) return true;
    const at = rev; saving = true; showSaved();
    try {
      const { res, data } = await postJson("/api/save", { steps: state.steps, style: state.style, encoder: state.encoder });
      if (res.status === 409) { startPolling(); return false; }
      if (!data.ok) throw new Error(data.error || "That change wasn't saved.");
      savedRev = at; savedAt = Date.now(); saveError = "";
      if (rev === at) { touched.clear(); take(data.manifest); } else saveTimer = setTimeout(save, 300);
      return rev === at;
    } catch (e) { saveError = e.message; toast(e.message, { kind: "err" }); return false; }
    finally { saving = false; showSaved(); }
  }
  function take(manifest) {  // server view: same steps, fresh "needs render" flags and transcripts
    const id = step() && step().clip_id; state = manifest; sel = Math.max(0, state.steps.findIndex(s => s.clip_id === id)); renderAll();
  }
  function showSaved() {
    const ago = Math.round((Date.now() - savedAt) / 1000);
    $("saveState").innerHTML = saveError ? `<span class="bad">Not Saved</span>` : renderJob && rev !== savedRev ? "Saves after the render" : saving || rev !== savedRev ? "Saving…" : savedAt ? (ago < 5 ? "Saved" : ago < 60 ? `Saved ${ago}s ago` : `Saved ${Math.round(ago / 60)} min ago`) : "";
  }
  setInterval(() => { if (savedAt && !saving) { $("saveState").setAttribute("aria-live", "off"); showSaved(); } }, 10000);
  window.addEventListener("beforeunload", e => { if (rev !== savedRev) { save(); e.preventDefault(); } });

  /* ---------- selection and URL ---------- */
  const TABS = { clip: "Clip", transcript: "Transcript", captions: "Captions", style: "Style" };
  const hashFor = id => "#clip=" + encodeURIComponent(id || "") + (tab === "clip" ? "" : "&tab=" + tab);
  function setHash() { history.replaceState(null, "", location.pathname + location.search + hashFor(step().clip_id)); }
  function readHash() {
    const h = new URLSearchParams(location.hash.slice(1)), i = state.steps.findIndex(s => s.clip_id === h.get("clip"));
    if (TABS[h.get("tab")]) tab = h.get("tab"); else if (h.get("clip")) tab = "clip";
    if (i >= 0) sel = i;
  }
  window.addEventListener("hashchange", () => { if (!state) return; const was = sel; readHash(); if (sel !== was) freshClip(); renderAll(); });
  function freshClip() { activeSeg = 0; showAllTx = false; clipVid.pause(); srcVid.pause(); regionsKey = ""; view = "rendered"; }
  function select(i) { sel = Math.max(0, Math.min(state.steps.length - 1, i)); freshClip(); setHash(); renderAll(); const a = document.querySelector(".clip[aria-current=true]"); if (a) a.scrollIntoView({ block: "nearest" }); }
  function setTab(t, focus) { tab = t; setHash(); renderTabs(); renderPanel(); if (focus) $("tab-" + t).focus(); }

  /* ---------- left: clips ---------- */
  function flag(i) {
    const s = state.steps[i], r = rec(i), m = maxLen();
    if (isOver(s)) return ["bad", ICON.warn, `Too long, ${clock(lenOf(s) - m.sec)} over`];
    if (r.error && !r.too_long) return ["bad", ICON.info, "Didn't render"];
    if (!r.clip_hash || r.error) return ["muted", ICON.todo, "Not rendered yet"];
    if (r.stale) return ["warnc", ICON.todo, "Needs render"];
    if (r.qa && (r.qa.issues || []).length) return ["warnc", ICON.info, "Check before upload"];
    return null;
  }
  function renderBin() {
    $("bin").innerHTML = LANES.map(([key, name, tone]) => {
      const items = state.steps.map((s, i) => [s, i]).filter(([s]) => (s.status || "review") === key);
      if (!items.length) return "";
      return `<section><h2 class="${tone}"><span class="muted">${name} <span class="num">${items.length}</span></span></h2><ul>${items.map(([s, i]) => {
        const f = flag(i);
        return `<li><a class="clip" href="${esc(hashFor(s.clip_id))}" aria-current="${i === sel}"><span class="n mono"><span class="sr">${label(s)}</span><span aria-hidden="true">${s.category === "tip" ? "T" : ""}${s.step_number}</span></span>
          <span class="t"><span title="${esc(s.title)}">${esc(s.title)}</span>${f ? `<span class="f ${f[0]}">${f[1]}${esc(f[2])}</span>` : ""}</span><span class="l mono ${isOver(s) ? "bad" : ""}">${clock(lenOf(s))}</span></a></li>`;
      }).join("")}</ul></section>`;
    }).join("") + `<button onclick="addClip()">Add Clip</button>`;
  }
  function addClip() {
    const base = segsOf(step()), t = view === "source" ? srcVid.currentTime : base[base.length - 1][1], n = Math.max(0, ...state.steps.filter(s => s.category !== "tip").map(s => s.step_number)) + 1;
    const len = Math.min(30, (maxLen() || { sec: 30 }).sec), end = srcVid.duration ? Math.min(srcVid.duration, t + len) : t + len, start = Math.max(0, Math.min(t, end - 5));
    undo.push({ data: snapshot(), at: 0 });
    const s = { clip_id: "new" + Date.now().toString(36), step_number: n, category: "step", title: "New Clip", segments: [[round2(start), round2(end)]], framing: step().framing, status: "tweaking", callouts: [], hashtags: [], description: "", speed: 1, zoom: 1, crop_x_ratio: 0.5 };
    state.steps.splice(sel + 1, 0, s); state.rendered_clips.splice(sel + 1, 0, {}); state.excerpts.splice(sel + 1, 0, ""); touched.add(s.clip_id);
    sel++; freshClip(); view = "source"; tab = "clip"; setHash(); changed(); seekSource(start); $("title").select();
  }
  function deleteClip() {
    if (state.steps.length < 2) { toast("A project needs at least one clip."); return; }
    const title = step().title; undo.push({ data: snapshot(), at: 0 }); const mark = undo.length;
    state.steps.splice(sel, 1); state.rendered_clips.splice(sel, 1); state.excerpts.splice(sel, 1);
    sel = Math.min(sel, state.steps.length - 1); freshClip(); setHash(); changed();
    toast(`Deleted “${title}”.`, { action: "Undo", run: () => { undo.length = Math.min(undo.length, mark); undoEdit(); } });
  }

  /* ---------- centre: preview ---------- */
  const LAYOUT = { "9:16": [1080, 1920], "4:5": [1080, 1350], "1:1": [1080, 1080], "16:9": [1920, 1080] };  // mirrors layout.py
  const SAFE = { "9:16": [210, 320, 120], "4:5": [60, 120, 60], "1:1": [40, 60, 40], "16:9": [54, 54, 54] };
  let zonesOn = localStorage.getItem("studioSafeZones") === "1";
  const shape = () => LAYOUT[(state.style || {}).aspect] ? state.style.aspect : "9:16";
  function toggleZones() { zonesOn = !zonesOn; localStorage.setItem("studioSafeZones", zonesOn ? "1" : "0"); if (zonesOn && view === "source") setView("rendered"); else renderStage(); }
  function renderStage() {
    const s = step(), r = rec(), file = r.short_path && r.clip_hash && !r.error ? fileName(r.short_path) : "", src = view === "source", m = maxLen(), n = [];
    $("statusSeg").innerHTML = LANES.map(([k, name]) => `<button aria-pressed="${(s.status || "review") === k}" onclick="setStatus('${k}')">${name}</button>`).join("");
    $("viewRendered").setAttribute("aria-pressed", !src); $("viewSource").setAttribute("aria-pressed", src);
    $("zonesBtn").setAttribute("aria-pressed", zonesOn); $("zonesBtn").textContent = zonesOn ? "Hide Safe Zones" : "Safe Zones";
    const over = isOver(s);
    if (over) n.push(note("warn", `Trim ${clock(lenOf(s) - m.sec)} to Fit ${clock(m.sec)}`, `<span>This clip runs ${clock(lenOf(s))}, over ${esc(m.name === "your custom limit" ? "your custom max" : "the " + m.name + " max")}. It won't render or export until it fits.</span>`));
    else if (r.error && !r.too_long) n.push(note("err", "This Clip Didn't Render", `<span style="max-height:90px;overflow:auto;white-space:pre-wrap">${esc(r.error)}</span>`));
    else if (file && r.stale) n.push(note("", "", `<span>You've changed this clip since it was rendered.${src ? "" : " The preview shows the old version."}</span>`));
    if (file && !r.stale && !over) {
      if (r.qa && (r.qa.issues || []).length) n.push(note("warn", "Check Before Upload", `<span>${r.qa.issues.map(esc).join("<br>")}</span>`));
      if ((r.over_limits || []).length) n.push(note("warn", "", `<span>Too long for ${r.over_limits.map(esc).join(", ")}.</span>`));
      if (r.title_warning) n.push(note("warn", "", `<span>${esc(r.title_warning)}</span>`));
    }
    $("notes").innerHTML = n.join("");

    const url = file ? withToken(`/media/${encodeURIComponent(file)}?v=${r.clip_hash}`) : "";
    if ((clipVid.getAttribute("src") || "") !== url) { if (url) clipVid.src = url; else { clipVid.removeAttribute("src"); clipVid.load(); } }
    clipVid.hidden = src || !url; srcVid.hidden = !src;
    $("noVideo").hidden = src || !!url;
    if (!src && !url) $("noVideo").innerHTML = `<span>${over ? "Trim this clip, then render it." : "This clip hasn't been rendered yet."}</span><button onclick="setView('source')">Watch Source</button>`;
    sizeFrame();
    const [W, H] = LAYOUT[shape()], [top, bottom, right] = SAFE[shape()], pc = (v, of) => (100 * v / of).toFixed(2) + "%";
    $("zones").innerHTML = zonesOn && !src ? `<div class="zone" style="left:0;right:0;top:0;height:${pc(top, H)};border-bottom-width:1px"></div><div class="zone" style="left:0;right:0;bottom:0;height:${pc(bottom, H)};border-top-width:1px"></div><div class="zone" style="right:0;top:${pc(top, H)};bottom:${pc(bottom, H)};width:${pc(right, W)};border-left-width:1px"></div>` : "";
    tick(true);
  }
  function sizeFrame() {  // largest frame of the right shape that fits the space left over
    const box = $("mon"), [W, H] = view === "source" ? [srcVid.videoWidth || 16, srcVid.videoHeight || 9] : LAYOUT[shape()], k = Math.min(box.clientWidth / W, box.clientHeight / H);
    $("frame").style.width = Math.floor(W * k) + "px"; $("frame").style.height = Math.floor(H * k) + "px";
  }
  new ResizeObserver(() => state && sizeFrame()).observe($("mon")); srcVid.addEventListener("loadedmetadata", () => { sizeFrame(); regionsKey = ""; renderTimeline(); });

  const vid = () => view === "source" ? srcVid : clipVid;
  // Clip time <-> source time through the current cuts.
  function toSource(t) { t *= Number(step().speed) || 1; const g = segsOf(step()); for (const x of g) { const d = (x[1] - x[0]) / segSpeed(x); if (t <= d) return x[0] + t * segSpeed(x); t -= d; } return g[g.length - 1][1]; }
  function toClip(src) { let a = 0; for (const x of segsOf(step())) { if (src >= x[0] - .05 && src <= x[1] + .05) return (a + (Math.min(x[1], Math.max(x[0], src)) - x[0]) / segSpeed(x)) / (Number(step().speed) || 1); a += (x[1] - x[0]) / segSpeed(x); } return null; }
  function setView(v) {
    if (v === view) return; const from = vid(), playing = !from.paused, t = from.currentTime; from.pause();
    if (v === "source") { const at = clipVid.getAttribute("src") && !rec().stale ? toSource(t) : segsOf(step())[0][0]; view = v; loadSource(); srcVid.currentTime = at; }
    else { const at = toClip(t); view = v; if (at != null && clipVid.getAttribute("src")) clipVid.currentTime = at; }
    renderStage(); if (playing) vid().play().catch(() => {});
  }
  function loadSource() { if (!srcVid.getAttribute("src") || srcVid.error) srcVid.src = withToken("/api/source_video"); }  // an earlier failed load is tried again
  srcVid.addEventListener("error", () => { if (view === "source") toast("The source video can't be played here. It may have moved, or this browser can't play its format.", { kind: "err" }); });
  function seekSource(t) { if (view !== "source") { view = "source"; clipVid.pause(); loadSource(); renderStage(); } srcVid.currentTime = Math.max(0, t); tick(true); }
  function togglePlay() {
    const v = vid(); if (view === "rendered" && !v.getAttribute("src")) { setView("source"); return togglePlay(); }
    if (!v.paused) { v.pause(); playingAll = false; $("allBtn").textContent = "Preview All"; return; }
    if (view === "source") { const g = segsOf(step()); if (srcVid.currentTime >= g[g.length - 1][1] - .05) srcVid.currentTime = g[0][0]; }
    v.play().catch(() => toast("This video can't be played in the browser.", { kind: "err" }));
  }
  function stepFrame(d) { const v = vid(); v.pause(); v.currentTime = Math.max(0, v.currentTime + d / 30); tick(true); }
  function toggleMute() { clipVid.muted = srcVid.muted = !clipVid.muted; localStorage.setItem("studioMuted", clipVid.muted ? "1" : "0"); drawMute(); }
  function drawMute() { $("muteBtn").setAttribute("aria-label", clipVid.muted ? "Unmute" : "Mute"); $("muteBtn").innerHTML = svg('<path d="M2 6v4h2.5L8 13V3L4.500 6z"/>' + (clipVid.muted ? '<path d="m11 6 4 4M15 6l-4 4"/>' : '<path d="M10.500 6a3 3 0 0 1 0 4M12.500 4a6 6 0 0 1 0 8"/>')); }
  clipVid.muted = srcVid.muted = localStorage.getItem("studioMuted") === "1"; drawMute();
  const PLAY = '<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4.500 2.500v11L13.500 8z"/></svg>', PAUSE = '<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4 3h3v10H4zM9 3h3v10H9z"/></svg>';
  let lastSrc = 0, wasPlaying = null;
  function tick(force) {
    if (!state) return; const v = vid(), playing = !v.paused && !v.ended;
    if (playing !== wasPlaying) { wasPlaying = playing; $("playBtn").innerHTML = playing ? PAUSE : PLAY; $("playBtn").setAttribute("aria-label", playing ? "Pause" : "Play"); }
    if (!playing && !force) return;
    let clipT, srcT;
    if (view === "source") {
      const g = segsOf(step()), t = srcVid.currentTime, i = g.findIndex(x => lastSrc >= x[0] - .05 && lastSrc < x[1]);
      if (playing) {  // play the cut: at the end of a segment jump to the next one
        srcVid.playbackRate = Math.min(8, (i >= 0 ? segSpeed(g[i]) : 1) * (Number(step().speed) || 1));
        if (i >= 0 && t >= g[i][1] && t - lastSrc < 1) { if (g[i + 1]) srcVid.currentTime = g[i + 1][0]; else { srcVid.pause(); srcVid.currentTime = g[i][1]; } }
      }
      lastSrc = srcT = srcVid.currentTime; clipT = toClip(srcT);
    } else { clipT = clipVid.currentTime; srcT = rec().stale ? null : toSource(clipT); }
    $("tNow").textContent = clipT == null ? "–:––.–" : clock(clipT, true); $("tEnd").textContent = clock(view === "rendered" && clipVid.duration ? clipVid.duration : lenOf(step()), true);
    $("tSrc").textContent = srcT == null ? "" : "Source " + clock(srcT, true);
    const p = $("ph"); if (p) { p.hidden = srcT == null; if (srcT != null) p.style.left = pos(srcT) + "%"; }
  }
  (function loop() { tick(); requestAnimationFrame(loop); })();
  for (const v of [clipVid, srcVid]) for (const ev of ["seeked", "pause", "play", "loadedmetadata"]) v.addEventListener(ev, () => { if (v === vid()) tick(true); });
  clipVid.addEventListener("ended", () => { if (playingAll) playNext(sel + 1); });
  function previewAll() { if (playingAll) { playingAll = false; vid().pause(); $("allBtn").textContent = "Preview All"; return; } playingAll = true; playNext(0); }
  function playNext(i) {
    while (i < state.steps.length && (!rec(i).clip_hash || rec(i).error)) i++;
    if (i >= state.steps.length) { playingAll = false; $("allBtn").textContent = "Preview All"; return; }
    select(i); $("allBtn").textContent = "Stop Preview"; clipVid.play().catch(() => {});
  }

  /* ---------- timeline ---------- */
  let regions = [], regionsKey = "", total = 1; const waves = new Map(); const round2 = n => Math.round(n * 100) / 100;
  // Show the source around each cut; far-apart cuts sit side by side with a break between them.
  function layRegions() {
    const g = segsOf(step()), pad = Math.max(4, g.reduce((a, x) => a + x[1] - x[0], 0) * .15), end = srcVid.duration || Infinity, r = [];
    for (const [a, b] of g.map(x => [Math.max(0, x[0] - pad), Math.min(end, x[1] + pad)]).sort((p, q) => p[0] - q[0])) { const l = r[r.length - 1]; if (l && a <= l.hi + 15) l.hi = Math.max(l.hi, b); else r.push({ lo: a, hi: Math.max(a + 1, b) }); }
    const sum = r.reduce((a, x) => a + x.hi - x.lo, 0), gap = sum * .025; let off = 0;
    for (const x of r) { x.off = off; off += x.hi - x.lo + gap; } regions = r; total = off - gap;
  }
  function pos(t) { let l = regions[0]; for (const r of regions) if (t >= r.lo) l = r; return 100 * (l.off + Math.max(0, Math.min(l.hi - l.lo, t - l.lo))) / total; }
  function timeAt(x) { const b = $("tlin").getBoundingClientRect(), u = Math.max(0, Math.min(1, (x - b.left) / b.width)) * total; let l = regions[0]; for (const r of regions) if (u >= r.off) l = r; return l.lo + Math.min(l.hi - l.lo, u - l.off); }
  function renderTimeline(force) {
    const g = segsOf(step()), key = step().clip_id + "|" + g.length;
    const outside = g.some(x => !regions.some(r => x[0] >= r.lo && x[1] <= r.hi));
    if (force || key !== regionsKey || outside) {
      regionsKey = key; layRegions(); const focus = document.activeElement && $("tl").contains(document.activeElement) ? document.activeElement.id : "";
      $("tl").innerHTML = `<div id="tlin">` + regions.map((r, i) => { const w = 100 * (r.hi - r.lo) / total, bars = Math.max(8, Math.round(w * 1.600)); return `<svg class="wave" data-k="${r.lo.toFixed(1)}|${r.hi.toFixed(1)}|${bars}" style="left:${100 * r.off / total}%;width:${w}%" viewBox="0 0 ${bars * 4} 46" preserveAspectRatio="none" aria-hidden="true"></svg>` + (i ? `<div class="gap" style="left:${100 * (regions[i - 1].off + regions[i - 1].hi - regions[i - 1].lo) / total}%;width:${100 * (r.off - regions[i - 1].off - regions[i - 1].hi + regions[i - 1].lo) / total}%"></div>` : ""); }).join("")
        + g.map((x, i) => `<div class="s" id="seg${i}"><i></i></div>` + [0, 1].map(e => `<button class="h" id="h${i}-${e}" role="slider" aria-label="Segment ${i + 1} ${e ? "end" : "start"}" data-i="${i}" data-e="${e}"></button>`).join("")).join("") + `<div class="p" id="ph"></div></div>`;
      if (focus && $(focus)) $(focus).focus(); drawWaves();
    }
    place(g); tick(true);
  }
  function place(g) {
    g.forEach((x, i) => {
      const a = pos(x[0]), b = pos(x[1]), el = $("seg" + i); el.style.left = a + "%"; el.style.width = Math.max(.2, b - a) + "%"; el.classList.toggle("on", i === activeSeg && g.length > 1);
      el.firstChild.textContent = segSpeed(x) !== 1 ? segSpeed(x) + "×" : g.length > 1 ? i + 1 : "";
      for (const e of [0, 1]) { const h = $(`h${i}-${e}`); h.style.left = (e ? b : a) + "%"; h.setAttribute("aria-valuemin", 0); h.setAttribute("aria-valuemax", Math.round(srcVid.duration || x[1] + 60)); h.setAttribute("aria-valuenow", x[e].toFixed(1)); h.setAttribute("aria-valuetext", clock(x[e], true)); }
    });
  }
  async function drawWaves() {
    for (const el of document.querySelectorAll("svg.wave")) {
      const k = el.dataset.k, [a, b, bars] = k.split("|");
      if (!waves.has(k)) try { const d = await (await api(`/api/waveform?start=${a}&end=${b}&bars=${bars}`)).json(); if (!d.ok) continue; waves.set(k, d.peaks); } catch (e) { continue; }
      if (el.isConnected) el.innerHTML = waves.get(k).map((v, i) => { const h = Math.max(1.500, v * 44); return `<rect x="${i * 4}" y="${23 - h / 2}" width="2.500" height="${h}" fill="#6f6f6f"/>`; }).join("");
    }
  }
  function bounded(g, i, e, t) {  // keep at least 0.3 s, and don't run into a neighbouring segment
    const lo = Math.max(0, ...g.filter((x, n) => n !== i && x[1] <= g[i][0] + .01).map(x => x[1])), hi = Math.min(srcVid.duration || Infinity, ...g.filter((x, n) => n !== i && x[0] >= g[i][1] - .01).map(x => x[0]));
    return round2(e ? Math.min(hi, Math.max(g[i][0] + .3, t)) : Math.max(lo, Math.min(g[i][1] - .3, t)));
  }
  function setSegs(g, same) { edit(s => { s.segments = g; s.start = s.end = null; }, { same }); }
  function moveEdge(i, e, t, same) { const g = segsOf(step()); activeSeg = i; g[i][e] = bounded(g, i, e, t); if (g[i][e] === segsOf(step())[i][e]) return; setSegs(g, same); seekSource(e ? Math.max(g[i][0], g[i][1] - 1) : g[i][0]); }
  let drag = null;
  $("tl").addEventListener("pointerdown", ev => {
    if (ev.button) return; const h = ev.target.closest(".h"); $("tl").setPointerCapture(ev.pointerId);
    if (h) { drag = { i: +h.dataset.i, e: +h.dataset.e, g: segsOf(step()), dx: ev.clientX - (h.getBoundingClientRect().left + h.offsetWidth / 2), moved: false }; activeSeg = drag.i; h.focus({ preventScroll: true }); ev.preventDefault(); if (view !== "source") seekSource(drag.g[drag.i][drag.e]); else srcVid.pause(); place(drag.g); }
    else { drag = { seek: true }; const t = timeAt(ev.clientX), i = segsOf(step()).findIndex(x => t >= x[0] && t <= x[1]); if (i >= 0) activeSeg = i; place(segsOf(step())); seekSource(t); lastSrc = t; }
  });
  $("tl").addEventListener("pointermove", ev => {
    if (!drag) return; if (drag.seek) { seekSource(timeAt(ev.clientX)); return; }
    const want = timeAt(ev.clientX - drag.dx);
    if (!drag.moved) {  // right after a split two handles share a spot: take the one that can move this way
      const at = drag.g[drag.i][drag.e], twin = drag.g.findIndex((x, n) => n !== drag.i && Math.abs(x[1 - drag.e] - at) < .02);
      if (twin >= 0 && (drag.e ? want > at : want < at)) { drag.i = activeSeg = twin; drag.e = 1 - drag.e; }
    }
    const t = bounded(drag.g, drag.i, drag.e, want); if (t === drag.g[drag.i][drag.e]) return;
    drag.moved = true; drag.g[drag.i][drag.e] = t; place(drag.g); srcVid.currentTime = t; $("tEnd").textContent = clock(lenOf({ segments: drag.g, speed: step().speed }), true);
  });
  const endDrag = () => { const d = drag; drag = null; if (d && d.moved) { setSegs(d.g); renderTimeline(true); } };
  $("tl").addEventListener("pointerup", endDrag); $("tl").addEventListener("pointercancel", endDrag);
  function setBound(e) {
    if (view !== "source") { setView("source"); srcVid.pause(); toast(`Now showing the source. Play to the right spot, then choose ${e ? "End Here" : "Start Here"} again.`); return; }
    const g = segsOf(step()), t = srcVid.currentTime, i = g.findIndex(x => t >= x[0] && t <= x[1]); moveEdgeHere(i >= 0 ? i : Math.min(activeSeg, g.length - 1), e, t);
  }
  function moveEdgeHere(i, e, t) { const g = segsOf(step()); activeSeg = i; const v = bounded(g, i, e, t); if (Math.abs(v - t) > .35) { toast(e ? "The end has to come after the start, and before the next segment." : "The start has to come before the end, and after the previous segment."); return; } g[i][e] = v; setSegs(g); renderTimeline(true); }
  function splitHere() {
    if (view !== "source") { setView("source"); srcVid.pause(); toast("Now showing the source. Play to the right spot, then choose Split again."); return; }
    const g = segsOf(step()), t = round2(srcVid.currentTime), i = g.findIndex(x => t > x[0] + .3 && t < x[1] - .3);
    if (i < 0) { toast("Move the playhead inside a segment to split it."); return; }
    const x = g[i]; g.splice(i, 1, [x[0], t, ...x.slice(2)], [t, ...x.slice(1)]); activeSeg = i + 1; setSegs(g); toast("Split. Drag the handles apart to cut out the middle.");
  }

  /* ---------- right: inspector ---------- */
  const opts = (list, cur) => list.map(([v, t]) => `<option value="${esc(v)}" ${String(v) === String(cur) ? "selected" : ""}>${esc(t)}</option>`).join("");
  function renderTabs() { $("tabs").innerHTML = Object.entries(TABS).map(([k, t]) => `<button role="tab" id="tab-${k}" aria-selected="${k === tab}" aria-controls="panel" tabindex="${k === tab ? 0 : -1}" onclick="setTab('${k}')" style="padding:0 4px">${t}</button>`).join(""); $("panel").setAttribute("aria-labelledby", "tab-" + tab); }
  $("tabs").addEventListener("keydown", e => { const k = Object.keys(TABS), d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); setTab(k[(k.indexOf(tab) + d + k.length) % k.length], true); } });
  const typing = el => !!el && (el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable || el.tagName === "INPUT" && !["checkbox", "radio", "range", "button"].includes(el.type));
  let panelLater = false;
  function renderPanel() {
    const el = document.activeElement, inside = el && $("panel").contains(el);
    if (inside && typing(el) && el.dataset.dirty) { panelLater = true; return; }  // don't overwrite what's being typed
    const id = inside && el.id, scroll = $("panel").closest(".pane").scrollTop, open = [...$("panel").querySelectorAll("details[open]")].map(d => d.id);
    $("panel").innerHTML = { clip: clipPanel, transcript: transcriptPanel, captions: captionsPanel, style: stylePanel }[tab]();
    open.forEach(d => $(d) && ($(d).open = true)); if (id && $(id)) $(id).focus({ preventScroll: true }); $("panel").closest(".pane").scrollTop = scroll;
  }
  $("panel").addEventListener("input", e => { e.target.dataset.dirty = "1"; }); $("panel").addEventListener("change", e => { delete e.target.dataset.dirty; }, true);
  $("panel").addEventListener("focusout", e => { delete e.target.dataset.dirty; if (panelLater) setTimeout(() => { panelLater = false; renderPanel(); }); });
  $("panel").addEventListener("keydown", e => { if (e.key === "Enter" && e.target.tagName === "INPUT" && !e.target.form) e.target.blur(); });
  const set = (key, v, o) => edit(s => { s[key] = v; }, o);

  function clipPanel() {
    const s = step(), g = segsOf(s), m = maxLen(), len = lenOf(s), over = isOver(s), words = (state.excerpts || [])[sel] || "", lines = words.trim().split(/(?<=[.!?])\s+/).filter(Boolean);
    return `<div class="field"><label for="title">Title</label><input id="title" value="${esc(s.title)}" autocomplete="off" onchange="setTitle(this)"></div>
      <div style="display:grid;grid-template-columns:minmax(0,1fr) 84px;gap:10px"><fieldset><legend>Badge</legend><div class="seg"><label><input type="radio" name="cat" ${s.category !== "tip" ? "checked" : ""} onchange="set('category','step')">Step</label><label><input type="radio" name="cat" ${s.category === "tip" ? "checked" : ""} onchange="set('category','tip')">Pro Tip</label></div></fieldset>
        <div class="field"><label for="num">Number</label><input class="mono" id="num" inputmode="numeric" autocomplete="off" value="${s.step_number}" onchange="setNumber(this)"></div></div>
      <div class="stack"><div style="display:flex;justify-content:space-between;font-size:13px"><h3>Length</h3><span class="mono ${over ? "bad" : ""}">${clock(len, true)}${m ? `<span class="muted"> of ${clock(m.sec)} max</span>` : ""}</span></div>
        ${m ? `<div class="meter" role="meter" aria-label="Clip length" aria-valuemin="0" aria-valuemax="${m.sec}" aria-valuenow="${Math.min(m.sec, len).toFixed(1)}" aria-valuetext="${clock(len)} of ${clock(m.sec)}"><div style="transform:scaleX(${Math.min(1, len / m.sec)});background:${over ? "var(--red)" : "var(--green)"}"></div></div><span class="small ${over ? "bad" : "muted"}">${over ? `Too long by ${clock(len - m.sec)}` : `Fits ${(state.style.target_platforms || []).map(p => p === "Custom" ? "your custom max" : p).map(esc).join(", ")}`}</span>` : `<span class="small muted">No length limit. Set one in Project Settings.</span>`}</div>
      <div class="stack"><h3>Segments</h3>${g.map((x, i) => `<div class="segrow"><span class="n mono">${i + 1}</span><input class="mono" id="s${i}a" aria-label="Segment ${i + 1} start" autocomplete="off" value="${clock(x[0], true)}" onchange="typeEdge(this,${i},0)"><input class="mono" id="s${i}b" aria-label="Segment ${i + 1} end" autocomplete="off" value="${clock(x[1], true)}" onchange="typeEdge(this,${i},1)"><button class="icon ghost" aria-label="Remove segment ${i + 1}" onclick="removeSeg(${i})" ${g.length < 2 ? "style=visibility:hidden" : ""}>${ICON.cross}</button></div>`).join("")}
        <button onclick="addSeg()" style="align-self:flex-start">Add Segment</button></div>
      ${lines.length ? `<div class="stack"><h3>First & Last Words</h3><p class="quote"><span class="muted">Opens</span><span>“${esc(lines[0])}”</span></p>${lines.length > 1 ? `<p class="quote"><span class="muted">Ends</span><span>“${esc(lines[lines.length - 1])}”</span></p>` : ""}</div>` : ""}
      <details id="dUpload"><summary>Upload Text</summary><div class="stack"><div class="field"><label for="desc">Description</label><textarea id="desc" rows="4" onchange="set('description',this.value,{keep:true})">${esc(s.description)}</textarea></div>
        <div class="field"><label for="tags">Hashtags</label><input id="tags" autocomplete="off" spellcheck="false" placeholder="concrete diy howto…" value="${esc((s.hashtags || []).join(" "))}" onchange="set('hashtags',this.value.split(/[\\s,#]+/).filter(Boolean),{keep:true})"></div></div></details>`;
  }
  function setTitle(el) { const v = el.value.trim(); if (!v) { el.value = step().title; toast("A clip needs a title."); return; } set("title", v); }
  function setNumber(el) { const n = Math.round(Number(el.value)); if (!(n >= 1)) { el.value = step().step_number; toast("Use a whole number from 1 up."); return; } set("step_number", n); }
  function parseTime(v) { const p = String(v).trim().split(":").map(Number); return !p.length || p.length > 3 || p.some(x => !isFinite(x) || x < 0) || !String(v).trim() ? null : p.reduce((a, x) => a * 60 + x, 0); }
  function typeEdge(el, i, e) {
    const t = parseTime(el.value), g = segsOf(step());
    if (t == null) { el.value = clock(g[i][e], true); toast("Type a time like 4:12.5."); return; }
    const v = bounded(g, i, e, t); if (Math.abs(v - t) > .05) toast(`Set to ${clock(v, true)}, the closest time that fits.`);
    activeSeg = i; g[i][e] = v; setSegs(g); seekSource(v); renderPanel();
  }
  function removeSeg(i) { const g = segsOf(step()); g.splice(i, 1); activeSeg = Math.min(activeSeg, g.length - 1); setSegs(g); }
  function addSeg() { const g = segsOf(step()), last = g[g.length - 1], end = srcVid.duration || Infinity, a = last[1] + 2; if (a + 1 > end) { toast("There's no video left after this clip."); return; } g.push([round2(a), round2(Math.min(end, a + 10))]); activeSeg = g.length - 1; setSegs(g); seekSource(a); }

  // Add or remove a source range, keeping any fast-forward speeds.
  function cutRange(a, b) { const g = segsOf(step()).flatMap(x => x[1] <= a || x[0] >= b ? [x] : [[x[0], round2(a), ...x.slice(2)], [round2(b), ...x.slice(1)]].filter(y => y[1] - y[0] >= .3)); if (!g.length) { toast("That would remove the whole clip."); return; } activeSeg = 0; setSegs(g); }
  function addRange(a, b) {
    const g = segsOf(step()), near = g.find(x => segSpeed(x) === 1 && (Math.abs(x[1] - a) < .6 || Math.abs(x[0] - b) < .6));
    if (near) { near[0] = round2(Math.min(near[0], a)); near[1] = round2(Math.max(near[1], b)); activeSeg = g.indexOf(near); }
    else { const at = g.findIndex(x => x[0] > a); g.splice(at < 0 ? g.length : at, 0, [round2(a), round2(b)]); activeSeg = at < 0 ? g.length - 1 : at; }
    setSegs(g);
  }
  function transcriptPanel() {
    if (!transcript.length) return `<p class="muted">This project has no transcript. Trim on the timeline instead.</p>`;
    const g = segsOf(step()), lo = Math.min(...g.map(x => x[0])) - 60, hi = Math.max(...g.map(x => x[1])) + 60, list = showAllTx ? transcript : transcript.filter(t => t.end >= lo && t.start <= hi);
    return `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px"><span class="muted small">${showAllTx ? "Whole video" : "One minute either side"}</span><button id="txAll" onclick="showAllTx=!showAllTx;renderPanel()">${showAllTx ? "Show Less" : "Show Whole Video"}</button></div>
      <div class="tx">${list.map(t => { const inside = g.some(x => t.end > x[0] + .1 && t.start < x[1] - .1), r = `${t.start},${t.end}`;
        return `<div class="${inside ? "in" : ""}"><button class="go" onclick="seekSource(${t.start})"><b>${clock(t.start)}</b>${inside ? `<span class="sr">In this clip. </span>` : ""}${esc(t.text)}</button><div class="acts"><button onclick="moveTo(0,${r})">Start Here</button><button onclick="moveTo(1,${r})">End Here</button>${inside ? `<button onclick="cutRange(${r})">Cut Out</button>` : `<button onclick="addRange(${r})">Add</button>`}</div></div>`; }).join("")}</div>`;
  }
  function moveTo(e, a, b) {  // start/end the clip at a sentence, dropping segments left outside
    const t = e ? b : a; let g = segsOf(step());
    g = e ? g.filter(x => x[0] < t - .3) : g.filter(x => x[1] > t + .3);
    if (!g.length) { toast(e ? "That's before the clip starts." : "That's after the clip ends."); return; }
    const x = e ? g.reduce((p, q) => q[1] > p[1] ? q : p) : g.reduce((p, q) => q[0] < p[0] ? q : p); x[e] = round2(t); activeSeg = g.indexOf(x); setSegs(g); seekSource(e ? Math.max(x[0], t - 2) : t);
  }

  function captionsPanel() {
    const s = step(), fixes = Object.entries(state.style.caption_fixes || {});
    return `<div class="stack"><h3>On-Screen Labels</h3><p class="muted small">Short notes over the video, like “40 mm cover”.</p>
      ${(s.callouts || []).map((c, i) => `<div style="display:grid;grid-template-columns:76px minmax(0,1fr) 32px;gap:6px"><input class="mono" id="co${i}t" aria-label="Label ${i + 1} time in the source" autocomplete="off" value="${clock(c.at, true)}" onchange="setCallout(${i},'at',this)" style="padding:0 6px"><input id="co${i}x" aria-label="Label ${i + 1} text" maxlength="60" autocomplete="off" value="${esc(c.text)}" onchange="setCallout(${i},'text',this)"><button class="icon ghost" aria-label="Remove label ${i + 1}" onclick="edit(s=>s.callouts.splice(${i},1))" style="min-height:40px">${ICON.cross}</button></div>`).join("")}
      <button onclick="addCallout()" style="align-self:flex-start">Add Label at Playhead</button></div>
      <div class="stack"><h3>Spelling Fixes for Every Clip</h3><p class="muted small">Replace words the transcript gets wrong.</p>
      ${fixes.map(([a, b], i) => `<div style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 32px;gap:6px"><input id="fx${i}a" aria-label="Wrong word ${i + 1}" autocomplete="off" value="${esc(a)}" onchange="setFix(${i},0,this.value)"><input id="fx${i}b" aria-label="Right word ${i + 1}" autocomplete="off" value="${esc(b)}" onchange="setFix(${i},1,this.value)"><button class="icon ghost" aria-label="Remove fix ${i + 1}" onclick="setFix(${i},0,'')" style="min-height:40px">${ICON.cross}</button></div>`).join("")}
      <form style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:6px" onsubmit="addFix(event)"><input id="fxNewA" aria-label="New fix, wrong word" autocomplete="off" placeholder="re bar…"><input id="fxNewB" aria-label="New fix, right word" autocomplete="off" placeholder="rebar…"><button style="min-height:40px">Add</button></form></div>`;
  }
  function addCallout() { const t = view === "source" ? srcVid.currentTime : toSource(clipVid.currentTime || 0); edit(s => { s.callouts = [...(s.callouts || []), { at: round2(t), duration: 3, text: "New label" }]; }); const el = $(`co${step().callouts.length - 1}x`); if (el) el.select(); }
  function setCallout(i, k, el) { const v = k === "at" ? parseTime(el.value) : el.value.trim(); if (v == null || v === "") { renderPanel(); toast(k === "at" ? "Type a time like 4:12.5." : "A label needs some text."); return; } edit(s => { s.callouts[i][k] = v; }); }
  function saveStyle(patch) { state.style = { ...state.style, ...patch }; (state.rendered_clips || []).forEach(r => { if (r.clip_hash) r.stale = true; }); changed(); }
  function setFix(i, side, v) { const f = Object.entries(state.style.caption_fixes || {}); if (side === 0 && !v.trim()) f.splice(i, 1); else f[i][side] = v.trim(); saveStyle({ caption_fixes: Object.fromEntries(f) }); }
  function addFix(ev) { ev.preventDefault(); const a = $("fxNewA").value.trim(), b = $("fxNewB").value.trim(); if (!a) { $("fxNewA").focus(); return; } delete $("fxNewA").dataset.dirty; delete $("fxNewB").dataset.dirty; saveStyle({ caption_fixes: { ...(state.style.caption_fixes || {}), [a]: b } }); $("fxNewA").focus(); }

  const FRAMING = [["branded_letterbox", "Brand Background"], ["blur_bg", "Blurred Background"], ["crop_center", "Fill, Center"], ["crop_left", "Fill, Left"], ["crop_right", "Fill, Right"], ["crop_custom", "Fill, Custom Position"]];
  function stylePanel() {
    const s = step(), zoom = Number(s.zoom) || 1, web = rec().landscape_path ? fileName(rec().landscape_path) : "", x = Math.round((s.crop_x_ratio ?? .5) * 100), sp = [1, 1.1, 1.25, 1.5]; if (!sp.includes(Number(s.speed) || 1)) sp.push(Number(s.speed));
    return `<div class="field"><label for="framing">Framing</label><select id="framing" onchange="set('framing',this.value)">${opts(FRAMING, s.framing)}</select></div>
      <div class="field"><label for="zoom">Zoom <span class="mono" id="zoomV" style="color:var(--text)">${zoom.toFixed(2)}×</span></label><input type="range" id="zoom" min="1" max="${Math.max(2.500, zoom)}" step="0.05" value="${zoom}" oninput="$('zoomV').textContent=Number(this.value).toFixed(2)+'×'" onchange="set('zoom',Number(this.value))"></div>
      ${s.framing === "crop_custom" || zoom > 1 ? `<div class="field"><label for="cropx">Position <span class="mono" id="cropV" style="color:var(--text)">${x}%</span> from left</label><input type="range" id="cropx" min="0" max="1" step="0.01" value="${s.crop_x_ratio ?? .5}" oninput="$('cropV').textContent=Math.round(this.value*100)+'%'" onchange="set('crop_x_ratio',Number(this.value))"></div>` : ""}
      <div class="field"><label for="speed">Speed</label><select id="speed" onchange="set('speed',Number(this.value))">${opts(sp.map(v => [v, v + "×"]), Number(s.speed) || 1)}</select></div>
      <div><label class="check"><input type="checkbox" id="web" ${s.export_landscape ? "checked" : ""} onchange="set('export_landscape',this.checked)">Also Export a 16:9 Web Clip</label>${web ? `<a class="small" href="${withToken(`/media/${encodeURIComponent(web)}?v=${rec().clip_hash || ""}`)}" target="_blank" rel="noopener">Open the 16:9 Clip</a>` : ""}</div>
      <details id="dKeys"><summary>Follow the Action (Advanced)</summary><div class="field"><label for="kf">Crop Keyframes</label><textarea class="mono" id="kf" rows="3" spellcheck="false" placeholder="4:12 30%&#10;4:20 65%…" onchange="setKeyframes(this)">${esc((s.crop_keyframes || []).map(k => `${clock(k[0], true)} ${Math.round(k[1] * 100)}%`).join("\n"))}</textarea><span class="muted small">One per line: source time, then position from the left.</span></div></details>`;
  }
  function setKeyframes(el) {
    const out = []; for (const line of el.value.split("\n").map(l => l.trim()).filter(Boolean)) { const m = line.match(/^(\S+)\s+([\d.]+)\s*%?$/), t = m && parseTime(m[1]), p = m && Number(m[2]); if (t == null || !(p >= 0 && p <= 100)) { toast(`“${line}” needs a time and a percentage, like 4:12 30%.`, { kind: "err" }); return; } out.push([t, p / 100]); }
    set("crop_keyframes", out.length ? out.sort((a, b) => a[0] - b[0]) : null);
  }

  /* ---------- status, render, export ---------- */
  function setStatus(k) { if ((step().status || "review") !== k) set("status", k, { keep: true }); }
  function approveNext() {
    const next = state.steps.findIndex((s, i) => i !== sel && s.status !== "approved" && i > sel), any = next >= 0 ? next : state.steps.findIndex((s, i) => i !== sel && s.status !== "approved");
    setStatus("approved"); if (any >= 0) select(any); else toast("Every clip is ready.", { action: "Export…", run: openExport });
  }
  const needs = () => state.steps.filter((s, i) => !isOver(s) && (!rec(i).clip_hash || rec(i).stale || rec(i).error));
  async function renderChanged() {
    if (renderJob) return; const todo = needs(), over = state.steps.filter(isOver).length;
    if (!todo.length) { toast(over ? `Nothing to render. ${plural(over, "clip")} still too long.` : "Every clip is up to date."); return; }
    while (saving) await new Promise(r => setTimeout(r, 50)); clearTimeout(saveTimer); const at = rev;
    try {
      const { data } = await postJson("/api/render", { steps: state.steps, style: state.style, encoder: state.encoder, incremental: true });
      if (!data.ok) throw new Error(data.error || "The render didn't start. Try again.");
      savedRev = at; savedAt = Date.now(); touched.clear(); startPolling();
    } catch (e) { toast(e.message, { kind: "err" }); }
  }
  let poll = null; function startPolling() { renderJob = renderJob || { running: true, message: "" }; topButtons(); clearInterval(poll); poll = setInterval(pollRender, 1000); pollRender(); }
  async function pollRender() {
    let job; try { job = (await (await api("/api/render_status")).json()).job; } catch (e) { return; } if (!poll) return;
    if (job.running) { renderJob = job; topButtons(); return; }
    clearInterval(poll); poll = null; renderJob = null;
    // Keep edits made during the render: those clips stay as they are here, the rest come from the server.
    const local = rev !== savedRev ? state.steps : null, style = state.style, mine = touched, fresh = await (await api("/api/project")).json();
    if (local) { const by = new Map(fresh.steps.map((s, i) => [s.clip_id, i])); const pick = k => local.map(s => by.has(s.clip_id) ? fresh[k][by.get(s.clip_id)] : k === "rendered_clips" ? {} : ""); fresh.rendered_clips = pick("rendered_clips"); fresh.excerpts = pick("excerpts"); fresh.steps = local.map(s => mine.has(s.clip_id) || !by.has(s.clip_id) ? s : fresh.steps[by.get(s.clip_id)]); fresh.style = style; }
    take(fresh); regionsKey = ""; renderTimeline(); if (local) save();
    if (job.error) { toast("The render stopped: " + job.error, { kind: "err" }); return; }
    const r = job.result; if (!r) return;
    const bits = [], pauses = (r.tightened_pauses || []).filter(t => t.action === "cut"), long = state.rendered_clips.filter(c => c.too_long).length, bad = Math.max(0, (r.clips_failed || 0) - long);
    if (pauses.length) bits.push(`${plural(pauses.length, "pause")} cut`); if ((r.snapped_edges || []).length) bits.push(`${plural(r.snapped_edges.length, "cut")} moved off mid-word`); if ((r.warnings || []).length) bits.push(r.warnings.join(" "));
    toast(`Rendered ${plural(r.clips_rendered, "clip")}${long ? `, ${long} too long` : ""}${bad ? `, ${bad} didn't render` : ""}.${bits.length ? " " + bits.join(". ") + "." : ""}`, { kind: bad ? "err" : "", ms: bits.length ? 9000 : 5000 });
  }
  function topButtons() {
    const n = needs().length, m = maxLen(), ready = exportRows().filter(r => !r[1]).length;
    for (const b of [$("renderBtn"), document.querySelector(".foot button")]) { b.disabled = !!renderJob; b.innerHTML = renderJob ? `${ICON.spin}Rendering${renderJob.total ? ` <span class="num">${Math.min(renderJob.total, renderJob.done + 1)}/${renderJob.total}</span>` : ""}…` : n ? `Render ${plural(n, "Change")}` : "Up to Date"; }
    $("exportBtn").textContent = ready ? `Export ${plural(ready, "Clip")}…` : "Export Clips…";
    $("maxBtn").innerHTML = m ? `<span class="muted">Max</span> <span class="mono">${clock(m.sec)}</span>` : `<span class="muted">No Max Length</span>`; $("maxBtn").setAttribute("aria-label", m ? `Max length ${clock(m.sec)}. Change` : "No max length. Change");
  }
  function exportRows() { return state.steps.map((s, i) => [s, i]).filter(([s]) => s.status === "approved").map(([s, i]) => { const r = rec(i); return [s, isOver(s) ? "Too long" : !r.clip_hash || r.error ? "Not rendered" : r.stale ? "Needs render" : ""]; }); }
  function openExport() {
    const rows = exportRows(), good = rows.filter(r => !r[1]).length, later = rows.filter(r => /render/.test(r[1])).length;
    $("exportBody").innerHTML = rows.length
      ? `<h2 id="exportTitle">Export ${plural(good, "Clip")}</h2><p class="muted">Copies your ready clips and an upload sheet into the project's ready_to_upload folder.</p><ul class="plain">${rows.map(([s, why]) => `<li><span>${esc(s.title)}</span><span class="small ${why ? "warnc" : "muted"}">${why || "Ready"}</span></li>`).join("")}</ul>
        ${good < rows.length ? `<p class="small muted">${plural(rows.length - good, "clip")} will be left out.${later ? " Render first to include the ones that need it." : ""}</p>` : ""}
        <div class="dlg-foot"><button onclick="$('exportDlg').close()" style="margin-right:auto">Cancel</button>${good ? `<button id="condBtn" onclick="makeCondensed()">Join Into One Video</button>` : ""}${later ? `<button class="${good ? "" : "primary"}" onclick="$('exportDlg').close();renderChanged()">Render First</button>` : ""}${good ? `<button class="primary" id="goExport" onclick="exportReady()">Export ${plural(good, "Clip")}</button>` : ""}</div>`
      : `<h2 id="exportTitle">No Clips Are Ready Yet</h2><p class="muted">Watch a clip, then choose Approve & Next. Ready clips are what gets exported.</p><div class="dlg-foot"><button class="primary" onclick="$('exportDlg').close()">Review Clips</button></div>`;
    $("exportDlg").showModal();
  }
  async function settled() { for (let i = 0; i < 100 && (saving || rev !== savedRev); i++) { if (!saving) await save(); if (renderJob || saveError) return false; await new Promise(r => setTimeout(r, 50)); } return !renderJob; }
  async function exportReady() {
    await busy($("goExport"), "Exporting…", async () => {
      try {
        if (!(await settled())) throw new Error(renderJob ? "Wait for the render to finish, then export." : "Your last change isn't saved yet. Try again.");
        const { res, data } = await postJson("/api/export_ready"); if (!res.ok || !data.ok) throw new Error(data.error || "The export didn't finish. Try again.");
        $("exportBody").innerHTML = `<h2 id="exportTitle">${plural(data.count, "Clip")} Exported</h2>${note("ok", "", `<span>The clips and upload_kit.csv are in</span><span class="mono" style="font-size:12px">${esc(data.ready_dir)}</span>`)}<div class="dlg-foot"><button onclick="$('exportDlg').close()">Done</button><button class="primary" onclick="reveal()">Show Folder</button></div>`;
      } catch (e) { toast(e.message, { kind: "err" }); $("exportDlg").close(); }
    });
  }
  async function reveal() { try { await postJson("/api/reveal", { ready: true }); } catch (e) { toast(e.message, { kind: "err" }); } }
  async function makeCondensed() {
    await busy($("condBtn"), "Joining…", async () => {
      try {
        if (!(await settled())) throw new Error("Wait for the render to finish, then try again.");
        const { res, data } = await postJson("/api/condensed", { only_approved: true }); if (!res.ok || !data.ok) throw new Error(data.error || "The clips weren't joined. Try again.");
        $("exportBody").innerHTML = `<h2 id="exportTitle">Condensed Video Ready</h2>${note("ok", "", `<span>${plural(data.clips_used, "clip")} joined with chapters, ${clock(data.duration_sec)} long.${(data.skipped || []).length ? ` ${plural(data.skipped.length, "clip")} left out.` : ""}</span><span class="mono" style="font-size:12px">${esc(data.file)}</span>`)}<div class="dlg-foot"><button onclick="$('exportDlg').close()">Done</button><a class="btn primary" target="_blank" rel="noopener" href="${esc(withToken(`/media/${encodeURIComponent(data.file)}?v=${Date.now()}`))}">Watch Video</a></div>`;
      } catch (e) { toast(e.message, { kind: "err" }); $("exportDlg").close(); }
    });
  }

  /* ---------- project settings ---------- */
  const hex = v => /^#[0-9a-f]{6}$/i.test(v) ? v : "#000000";
  function openSettings(focus) {
    const s = state.style, limits = s.duration_limits || {}, picked = new Set(s.target_platforms || []);
    $("platforms").innerHTML = Object.keys(limits).map(n => `<label class="chip"><input type="checkbox" class="pf" value="${esc(n)}" ${picked.has(n) ? "checked" : ""}>${esc(n)}<span class="end mono">${clock(limits[n])}</span></label>`).join("") + `<label class="chip"><input type="checkbox" class="pf" value="Custom" ${picked.has("Custom") ? "checked" : ""}>Custom</label>`;
    $("customMax").value = s.custom_max_sec ?? ""; $("aspect").value = shape(); $("encoder").value = state.encoder || "cpu"; $("tightenPauses").value = s.tighten_pauses_sec || ""; $("brandName").value = s.brand_name || "";
    $("bgColor").value = s.bg_color || "#0F172A"; $("accentColor").value = s.accent_color || "#F59E0B"; $("bgPick").value = hex($("bgColor").value); $("accentPick").value = hex($("accentColor").value); $("endCardText").value = s.end_card_text || ""; $("showStepTotal").checked = !!s.show_step_total;
    $("setErr").hidden = true; maxNote(); $("setDlg").showModal(); if (focus) $("platforms").querySelector("input").focus();
  }
  for (const [t, p] of [["bgColor", "bgPick"], ["accentColor", "accentPick"]]) $(t).addEventListener("input", () => { $(p).value = hex($(t).value.trim()); });
  function formPlatforms() { const raw = $("customMax").value.trim(), picked = [...document.querySelectorAll(".pf:checked")].map(b => b.value); return { target_platforms: picked, custom_max_sec: picked.includes("Custom") && raw !== "" ? Number(raw) : null }; }
  function maxNote() {
    const f = formPlatforms(), st = { ...state.style, ...f }, m = maxOf(st), over = m ? state.steps.filter(s => lenOf(s) > m.sec + .05).length : 0; $("customRow").style.display = f.target_platforms.includes("Custom") ? "flex" : "none";
    $("maxNote").innerHTML = m ? `Longest clip allowed: <b class="num" style="color:var(--text);font-weight:500">${clock(m.sec)}</b>${over ? `. <span class="bad">${plural(over, "clip")} over.</span>` : ""}` : "No length limit. Pick a platform to set one.";
  }
  $("platforms").addEventListener("change", e => { maxNote(); if (e.target.value === "Custom" && e.target.checked) $("customMax").focus(); });
  async function saveSettings(ev) {
    ev.preventDefault(); const f = formPlatforms(), pause = Number($("tightenPauses").value.trim() || 0); $("setErr").hidden = true;
    const bad = (id, msg) => { $("setErr").textContent = msg; $("setErr").hidden = false; $(id).focus(); };
    if (f.custom_max_sec !== null && !(f.custom_max_sec >= 5)) return bad("customMax", "Custom Max needs at least 5 seconds. Leave it empty for no limit.");
    if (!(pause >= 0 && pause <= 10)) return bad("tightenPauses", "Use a pause length from 0 to 10 seconds.");
    for (const id of ["bgColor", "accentColor"]) if (!/^#[0-9a-f]{6}$/i.test($(id).value.trim())) return bad(id, "Use a color like #0F172A.");
    if (renderJob) return bad("setSave", "Wait for the render to finish, then save.");
    const style = { ...state.style, ...f, aspect: $("aspect").value, tighten_pauses_sec: pause, brand_name: $("brandName").value.trim(), bg_color: $("bgColor").value.trim(), accent_color: $("accentColor").value.trim(), end_card_text: $("endCardText").value.trim(), show_step_total: $("showStepTotal").checked };
    await busy($("setSave"), "Saving…", async () => {
      try {
        while (saving) await new Promise(r => setTimeout(r, 50)); clearTimeout(saveTimer); const at = rev;
        const { data } = await postJson("/api/save", { steps: state.steps, style, encoder: $("encoder").value }); if (!data.ok) return bad("setSave", data.error || "Those settings weren't saved. Try again.");
        savedRev = at; savedAt = Date.now(); take(data.manifest); showSaved(); $("setDlg").close(); const n = needs().length; toast(n ? `Settings saved. ${plural(n, "clip")} to render.` : "Settings saved.");
      } catch (e) { bad("setSave", e.message); }
    });
  }

  /* ---------- keyboard ---------- */
  const KEYS = [["Space", "Play or pause"], ["← →", "Back or forward 1 second (Shift: 5)"], [", .", "Back or forward one frame"], ["↑ ↓", "Previous or next clip"], ["[ ]", "Start or end here"], ["S", "Split at the playhead"], ["V", "Switch between Rendered and Source"], ["A", "Approve and go to the next clip"], ["R", "Render changes"], ["Ctrl + Z", "Undo"], ["On a handle: ← →", "Nudge 0.1 seconds (Shift: 1)"]];
  function openKeys() { $("keysList").innerHTML = KEYS.map(([k, t]) => `<li><span>${t}</span><kbd>${k}</kbd></li>`).join(""); $("keysDlg").showModal(); }
  document.addEventListener("keydown", ev => {
    const el = ev.target, k = ev.key; if (!state || document.querySelector("dialog[open]") || typing(el)) return;
    if ((ev.ctrlKey || ev.metaKey) && k.toLowerCase() === "z" && !ev.shiftKey) { ev.preventDefault(); undoEdit(); return; }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (k === " " && /^(BUTTON|A|SUMMARY)$/.test(el.tagName) && !el.classList.contains("h")) return;  // let the control work
    if (el.type === "checkbox" || el.type === "radio" || el.type === "range") return;
    if (el.classList && el.classList.contains("h") && (k === "ArrowLeft" || k === "ArrowRight")) { ev.preventDefault(); const i = +el.dataset.i, e = +el.dataset.e; moveEdge(i, e, segsOf(step())[i][e] + (k === "ArrowLeft" ? -1 : 1) * (ev.shiftKey ? 1 : .1), `h${i}${e}`); return; }
    const seek = d => { const v = vid(); v.currentTime = Math.max(0, v.currentTime + d); if (v === srcVid) lastSrc = v.currentTime; tick(true); };
    const act = { " ": togglePlay, ArrowLeft: () => seek(ev.shiftKey ? -5 : -1), ArrowRight: () => seek(ev.shiftKey ? 5 : 1), ",": () => stepFrame(-1), ".": () => stepFrame(1), ArrowUp: () => select(sel - 1), ArrowDown: () => select(sel + 1),
      "[": () => setBound(0), "]": () => setBound(1), s: splitHere, v: () => setView(view === "source" ? "rendered" : "source"), a: approveNext, r: renderChanged, "?": openKeys }[k.length === 1 ? k.toLowerCase() : k];
    if (act) { ev.preventDefault(); act(); }
  });

  function renderAll() { if (!state || !state.steps.length) return; topButtons(); renderBin(); renderTabs(); renderPanel(); renderStage(); renderTimeline(); showSaved(); }
  async function init() {
    $("homeLink").hidden = !BASE; const res = await api("/api/project");
    if (res.status === 401) { $("projTitle").textContent = "Not Signed In"; $("notes").innerHTML = note("err", "Open the Studio Again", "<span>Use the desktop shortcut, or run step-shorts-cli studio.</span>"); return; }
    state = await res.json(); const name = fileName(state.video_path).replace(/\.[^.]+$/, ""); $("projTitle").textContent = name; $("projTitle").title = state.project_json_path; document.title = name + " · Review Studio";
    readHash(); renderAll(); loadSource(); if (state.render_job && state.render_job.running) startPolling();
    try { transcript = (await (await api("/api/transcript")).json()).segments || []; } catch (e) {} if (tab === "transcript") renderPanel();
  }
  init();
</script>
</body>
</html>
"""
