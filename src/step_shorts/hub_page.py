"""Studio Home page (served at `/` by hub.py). Shared look and helpers come from ui_assets.py."""

HOME_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Projects · Step Shorts Studio</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="preload" href="/assets/geist.woff2" as="font" type="font/woff2" crossorigin>
<meta name="theme-color" content="#0a0a0a">
<link rel="icon" href="/icons/icon-192.png">
<style>
/*BASE_CSS*/
  header { display:flex; flex-wrap:wrap; align-items:center; gap:8px 16px; padding:12px 32px; border-bottom:1px solid var(--line); }
  .logo { display:flex; align-items:center; gap:10px; font-weight:600; font-size:15px; text-decoration:none; min-height:36px; }
  .grow { flex:1; }
  .home { max-width:1440px; margin:0 auto; padding:32px; display:grid; grid-template-columns:minmax(0,420px) minmax(0,1fr); gap:32px; align-items:start; }
  .col { display:flex; flex-direction:column; gap:24px; min-width:0; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:20px; display:flex; flex-direction:column; gap:16px;
    box-shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px rgba(0,0,0,.3); }
  .card form, #jobView { display:flex; flex-direction:column; gap:16px; min-width:0; }
  .card h2 { font-size:16px; }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  .two { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
  .drop { border:1px dashed rgba(255,255,255,.24); border-radius:8px; padding:20px 16px; display:flex; flex-direction:column; align-items:center; gap:6px; text-align:center; overflow-wrap:anywhere; }
  .drop.over { border-color:var(--amber); background:rgba(245,165,36,.08); }
  .drop .btn { margin-top:6px; position:relative; }
  .drop .btn input { position:absolute; inset:0; opacity:0; cursor:pointer; width:100%; }
  .drop .btn:has(:focus-visible) { outline:2px solid var(--blue); outline-offset:2px; }
  .drop .meter { width:100%; margin-top:8px; }
  details > summary { cursor:pointer; min-height:28px; color:var(--muted); font-size:13px; line-height:28px; }
  details > summary:hover { color:var(--text); }
  details[open] > div { margin-top:10px; }
  .stages { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:10px; }
  .stages li { display:flex; align-items:center; gap:10px; }
  .stages svg { flex:none; }
  .stages .d { margin-left:auto; color:var(--muted); font-size:12px; }
  .skel { display:flex; gap:10px; align-items:center; padding:10px 12px; min-height:44px; border-bottom:1px solid var(--line); }
  .skel i { height:10px; border-radius:4px; background:#222; }
  .clips { list-style:none; margin:0; padding:0; border:1px solid var(--line); border-radius:8px; max-height:340px; overflow:auto; overscroll-behavior:contain; }
  .clips a { display:flex; align-items:center; gap:10px; min-height:44px; padding:6px 12px; text-decoration:none; border-bottom:1px solid var(--line); }
  .clips a:focus-visible { outline-offset:-2px; }
  .clips li:last-child a, .skel:last-child { border-bottom:0; }
  .clips a:hover { background:rgba(255,255,255,.05); }
  .clips .t { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .log { font-size:12px; color:var(--muted); max-height:160px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; background:var(--bg); border-radius:6px; padding:10px; }
  .phead { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
  .phead h1 { font-size:24px; letter-spacing:-.02em; scroll-margin-top:24px; outline:none; }
  .phead h1 span { color:var(--muted); font-weight:400; }
  .phead .btns { display:flex; flex-wrap:wrap; gap:8px; margin-left:auto; }
  .phead #q { width:220px; min-height:36px; } .phead #sort { width:auto; min-height:36px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(min(250px,100%),1fr)); gap:16px; }
  .proj { position:relative; background:var(--panel); border:1px solid var(--line); border-radius:12px; overflow:hidden; display:flex; flex-direction:column; }
  .proj:hover { border-color:rgba(255,255,255,.28); }
  .proj:has(.name:focus-visible) { outline:2px solid var(--blue); outline-offset:2px; }
  .thumb { position:relative; aspect-ratio:16/9; background:#1a1a1a; border-bottom:1px solid var(--line); display:flex; align-items:center; justify-content:center; }
  .thumb video { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; }
  .thumb .len { position:absolute; right:8px; bottom:8px; font-size:12px; background:rgba(0,0,0,.8); color:var(--text); padding:1px 6px; border-radius:4px; }
  .proj .b { padding:14px; display:flex; flex-direction:column; gap:10px; flex:1; }
  .proj .name { flex:1; min-width:0; font-weight:500; text-decoration:none; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; outline:none; }
  .proj a.name::after { content:""; position:absolute; inset:0; }
  .proj .menu { position:relative; z-index:1; margin:-6px -6px -6px 0; }
  .proj .meta { display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px; font-size:13px; color:var(--muted); }
  .add { min-height:220px; border-radius:12px; border:1px dashed rgba(255,255,255,.22); flex-direction:column; color:var(--muted); }
  .add b { color:var(--text); font-weight:500; }
  .empty { border:1px solid var(--line); border-radius:12px; padding:48px 24px; text-align:center; display:flex; flex-direction:column; align-items:center; gap:12px; }
  .empty h2 { font-size:18px; }
  .pop { position:fixed; inset:auto; margin:0; min-width:190px; padding:4px; border-radius:8px; border:1px solid var(--line2); background:var(--raised); color:var(--text); box-shadow:0 2px 4px rgba(0,0,0,.4),0 12px 32px rgba(0,0,0,.5); }
  .pop button { width:100%; justify-content:flex-start; border:0; font-weight:400; }
  @media (pointer:coarse) { #createBtn kbd { display:none; } }
  @media (max-width:980px) { .home { grid-template-columns:minmax(0,1fr); } }
  @media (max-width:600px) { header { padding:12px 16px; } .home { padding:20px 16px; } .phead .btns { width:100%; margin:0; } .phead #q { width:100%; } .phead #sort { width:100%; } }
</style>
</head>
<body>
<a class="skip" href="#projectsTitle">Skip to Projects</a>
<header>
  <a class="logo" href="/"><img src="/icons/icon-192.png" alt="" width="28" height="28"><span translate="no">Step Shorts Studio</span></a>
  <span class="muted small" id="brandNote"></span>
  <span class="grow"></span>
  <button id="installBtn" class="hidden" onclick="installApp()">Install App</button>
  <button class="ghost" onclick="stopStudio()">Stop Studio…</button>
</header>

<main class="home" id="main">
  <div class="col">
    <section class="card" id="newCard" aria-labelledby="newTitle">
      <h2 id="newTitle" tabindex="-1" style="outline:none">New Project</h2>

      <form id="formView" onsubmit="createProject(event)" novalidate>
        <div class="drop" id="drop">
          <span class="muted"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg></span>
          <strong id="dropTitle" style="font-weight:500" aria-live="polite">Drop a Video to Start</strong>
          <span class="muted small" id="dropSub">It's copied to your videos folder on this computer.</span>
          <div class="meter hidden" id="uploadBar" role="progressbar" aria-label="Copying video" aria-valuemin="0" aria-valuemax="100"><div></div></div>
          <label class="btn">Browse Files…<input type="file" id="fileInput" accept="video/*" aria-label="Browse for a video file"></label>
        </div>

        <div class="field">
          <label for="videoSelect">Video</label>
          <select id="videoSelect" name="video" onchange="videoChanged()"></select>
          <input class="mono hidden" type="text" id="videoPath" name="video_path" aria-label="Full path to the video" autocomplete="off" spellcheck="false" placeholder="D:\Footage\build.mp4…">
          <span class="error hidden" id="videoErr" role="alert"></span>
        </div>

        <fieldset><legend>Shape</legend>
          <div class="seg" id="aspect">
            <label><input type="radio" name="aspect" value="9:16">9:16</label>
            <label><input type="radio" name="aspect" value="4:5">4:5</label>
            <label><input type="radio" name="aspect" value="1:1">1:1</label>
            <label><input type="radio" name="aspect" value="16:9">16:9</label>
          </div>
          <p class="muted small" id="aspectNote" style="margin-top:6px"></p>
        </fieldset>

        <fieldset><legend>Target Platforms</legend>
          <div class="chips" id="platforms"></div>
          <div class="row hidden" id="customRow" style="margin-top:10px">
            <label for="customMax" class="label">Custom Max</label>
            <input class="mono" id="customMax" name="custom_max_sec" inputmode="numeric" autocomplete="off" style="width:84px;min-height:36px" oninput="maxNote()">
            <span class="muted small">seconds, empty for no limit</span>
          </div>
          <p class="muted small" id="maxNote" style="margin-top:8px" aria-live="polite"></p>
        </fieldset>

        <div class="field" id="instructionsField">
          <label for="instructions">Instructions for the AI (Optional)</label>
          <textarea id="instructions" name="instructions" rows="2" placeholder="Skip the intro. Keep safety warnings as tips…"></textarea>
        </div>

        <details id="more"><summary>More Options</summary><div style="display:flex;flex-direction:column;gap:12px">
          <div class="field"><label for="focus">What to Cut</label>
            <select id="focus" name="focus"><option value="steps_and_tips">Every Step &amp; the Best Tips</option><option value="steps_only">Core Steps Only</option><option value="highlights">Highlights</option></select></div>
          <div class="two">
            <div class="field"><label for="maxClips">Max Clips</label><input class="mono" id="maxClips" name="max_clips" inputmode="numeric" autocomplete="off" value="12"></div>
            <div class="field"><label for="plannerChoice">Choose Clips With</label><select id="plannerChoice" name="planner" onchange="plannerChanged()"><option value="model">AI Model</option><option value="auto">Pauses Only, No AI</option></select></div>
          </div></div>
        </details>

        <p class="muted small" id="plannerNote"></p>
        <p class="error hidden" id="formErr" role="alert"></p>
        <button class="primary big" id="createBtn">Make Clips <kbd>Ctrl&nbsp;+&nbsp;Enter</kbd></button>
      </form>

      <div id="jobView" class="hidden"></div>
      <p class="sr" id="jobLive" aria-live="polite"></p>
    </section>

    <section class="card" id="modelCard" aria-labelledby="modelTitle">
      <div><h2 id="modelTitle">AI Model</h2><p class="muted small">Picks and titles your clips. Use Claude, OpenAI, Gemini or a model on this computer.</p></div>
      <form onsubmit="saveModel(event)" novalidate>
        <div class="field"><label for="mPreset">Provider</label><select id="mPreset" name="provider" onchange="presetChanged()"></select></div>
        <div class="field" id="mUrlRow"><label for="mUrl">Server URL</label><input class="mono" type="url" id="mUrl" name="base_url" autocomplete="off" spellcheck="false"></div>
        <div class="field" id="mModelRow"><label for="mModel">Model</label>
          <div style="display:flex;gap:8px"><input class="mono" id="mModel" name="model" list="mModelList" translate="no" autocomplete="off" spellcheck="false"><button type="button" id="listBtn" onclick="loadModels()" style="min-height:40px">List Models</button></div>
          <datalist id="mModelList"></datalist></div>
        <div class="field" id="mEffortRow"><label for="mEffort">Effort</label>
          <select id="mEffort" name="effort"><option value="low">Low, Fastest</option><option value="medium">Medium</option><option value="high">High, Most Careful</option></select></div>
        <div class="field" id="mKeyRow"><label for="mKey">API Key</label>
          <input class="mono" type="password" id="mKey" name="api_key" autocomplete="off" spellcheck="false" aria-describedby="mKeyStatus">
          <span class="muted small" id="mKeyStatus"></span></div>
        <div class="row">
          <button class="primary" id="saveBtn">Save Model</button>
          <button type="button" id="testBtn" onclick="testModel()">Test Connection</button>
          <button type="button" class="danger" id="removeKeyBtn" onclick="clearKey()" style="margin-left:auto;padding:0 8px">Remove Key…</button>
        </div>
        <div id="mMsg" aria-live="polite"></div>
      </form>
    </section>
  </div>

  <section class="col" style="gap:16px" aria-labelledby="projectsTitle">
    <div class="phead">
      <h1 id="projectsTitle" tabindex="-1">Projects <span class="num" id="pCount"></span></h1>
      <div class="btns">
        <input type="search" id="q" aria-label="Search projects" autocomplete="off" placeholder="Search Projects…" oninput="filterChanged()">
        <select id="sort" aria-label="Sort projects" onchange="filterChanged()"><option value="recent">Last Opened</option><option value="name">Name</option><option value="clips">Most Clips</option></select>
      </div>
    </div>
    <div class="grid" id="projects"></div>
    <div id="projEmpty"></div>
  </section>
</main>

<dialog id="openDlg" aria-labelledby="openTitle">
  <form class="dlg" onsubmit="submitOpen(event)" novalidate>
    <h2 id="openTitle">Open Project Folder</h2>
    <div class="field"><label for="openPath">Folder Path</label>
      <input class="mono" id="openPath" autocomplete="off" spellcheck="false" placeholder="D:\Footage\build_shorts…">
      <span class="muted small">Paste the path of the folder that holds project.json.</span>
      <span class="error hidden" id="openErr" role="alert"></span></div>
    <div class="dlg-foot"><button type="button" onclick="$('openDlg').close()">Cancel</button><button class="primary">Open Project</button></div>
  </form>
</dialog>
<div class="pop" id="menu" popover>
  <button id="menuFolder" onclick="menuDo('folder')">Show Folder</button>
  <button class="danger" onclick="menuDo('remove')">Remove From List</button>
</div>
<div id="toast" role="status" aria-live="polite"></div>

<script>
/*BASE_JS*/
  const params = new URLSearchParams(location.search);
  const TOKEN = params.get("token") || "";
  function setQuery(u) { const s = u.toString(); history.replaceState(null, "", "/" + (s ? "?" + s : "")); }
  if (TOKEN || params.has("code")) { params.delete("token"); params.delete("code"); setQuery(params); }  // signed in by cookie now
  $("q").value = params.get("q") || "";
  $("sort").value = ["name", "clips"].includes(params.get("sort")) ? params.get("sort") : "recent";

  function api(path, opts = {}) {
    opts.headers = Object.assign({}, opts.headers || {}, TOKEN ? { "X-Studio-Token": TOKEN } : {});
    opts.credentials = "same-origin";
    return fetch(path, opts);
  }
  async function postJson(path, body) {
    try {
      const res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
      let data = {}; try { data = await res.json(); } catch (e) {}
      if (!res.ok && !data.error) data.error = `The Studio answered with error ${res.status}. Try again.`;
      return { res, data };
    } catch (e) { return { res: { ok: false, status: 0 }, data: { ok: false, error: "The Studio isn't answering. Start it again from the desktop shortcut." } }; }
  }
  let state = null, polling = null, uploading = false;

  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  let installEvent = null;
  window.addEventListener("beforeinstallprompt", e => { e.preventDefault(); installEvent = e; $("installBtn").classList.remove("hidden"); });
  async function installApp() { if (!installEvent) return; installEvent.prompt(); await installEvent.userChoice; installEvent = null; $("installBtn").classList.add("hidden"); }
  window.addEventListener("beforeunload", e => { if (uploading) e.preventDefault(); });

  function endScreen(title, text) {
    document.body.innerHTML = `<main style="padding:64px 32px;max-width:640px;margin:0 auto"><h1 style="font-size:24px">${title}</h1><p class="muted" style="margin-top:12px">${text}</p></main>`;
    document.title = title + " · Step Shorts Studio";
  }
  async function load() {
    const res = await api("/api/hub/state");
    if (res.status === 401) { endScreen("Not Signed In", "Open the Studio with its desktop shortcut, or run <code class=mono>step-shorts-cli studio</code>."); return; }
    state = await res.json();
    renderProjects(); renderVideos(); renderForm(); renderModel();
    $("brandNote").textContent = state.brand_loaded_from ? "Brand: " + state.brand_loaded_from.split(/[\\/]/).slice(-2).join("/") : "";
    const job = state.job || {};
    if (job.running) startPolling();
    if (job.running || ((job.result || job.error || job.cancelled) && sessionStorage.getItem("dismissedJob") !== job.id)) showJob(job);
  }

  /* ---------- projects ---------- */
  const rel = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  function ago(ts) {
    if (!ts) return "";
    const s = ts - Date.now() / 1000;
    if (s > -60) return "Just now";
    if (s > -3600) return rel.format(Math.round(s / 60), "minute");
    if (s > -86400) return rel.format(Math.round(s / 3600), "hour");
    if (s > -604800) return rel.format(Math.round(s / 86400), "day");
    return new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }
  function projStatus(p) {
    if (!p.exists) return ["t-grey", "Moved or Deleted"];
    if (p.failed) return ["t-red", `${p.failed} Failed`];
    if (p.too_long) return ["t-amber", `${p.too_long} Too Long`];
    if (p.clips && p.approved === p.clips) return p.exported ? ["t-grey", "Exported"] : ["t-green", "Ready to Export"];
    return ["t-blue", p.approved ? `${p.approved} of ${p.clips} Ready` : "Needs Review"];
  }
  function filterChanged() {
    const q = $("q").value.trim(), s = $("sort").value, u = new URLSearchParams();
    if (q) u.set("q", q);
    if (s !== "recent") u.set("sort", s);
    setQuery(u); renderProjects();
  }
  // Projects from the same video share a title, so those show their folder name instead.
  const projName = p => p.title && state.projects.filter(x => x.title === p.title).length < 2 ? p.title : p.path.split(/[\\/]/).slice(-2)[0];
  function renderProjects() {
    const all = state.projects || [], q = $("q").value.trim().toLowerCase(), sort = $("sort").value;
    const list = all.filter(p => !q || `${p.title || ""} ${p.path}`.toLowerCase().includes(q));
    if (sort === "name") list.sort((a, b) => projName(a).localeCompare(projName(b)));
    if (sort === "clips") list.sort((a, b) => (b.clips || 0) - (a.clips || 0));
    $("pCount").textContent = all.length ? (q ? `${list.length} of ${all.length}` : all.length) : "";
    const cards = list.map(p => {
      const [tone, label] = projStatus(p), name = projName(p);
      return `<article class="proj">
        <div class="thumb">${p.exists && p.preview
          ? `<video muted preload="metadata" playsinline tabindex="-1" aria-hidden="true" src="/p/${p.id}/media/${encodeURIComponent(p.preview)}#t=1"></video>`
          : `<span class="small muted">${p.exists ? "Not Rendered Yet" : "Files Not Found"}</span>`}
          ${p.source_duration_sec ? `<span class="len mono"><span class="sr">Source length </span>${clock(p.source_duration_sec)}</span>` : ""}</div>
        <div class="b">
          <div style="display:flex;align-items:center;gap:8px">
            ${p.exists ? `<a class="name" href="/p/${p.id}/" title="${esc(p.path)}">${esc(name)}</a>` : `<span class="name" title="${esc(p.path)}">${esc(name)}</span>`}
            <button class="icon ghost menu" aria-label="Actions for ${esc(name)}" aria-haspopup="true" onclick="openMenu(event,'${p.id}')"><svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="3" cy="8" r="1.3"/><circle cx="8" cy="8" r="1.3"/><circle cx="13" cy="8" r="1.3"/></svg></button>
          </div>
          <div class="meta"><span class="pill ${tone}"><span>${label}</span></span>${p.exists ? `<span class="num">${plural(p.clips, "clip")}</span><span>${ago(p.last_opened || p.modified)}</span>` : ""}</div>
        </div></article>`;
    }).join("");
    $("projects").innerHTML = cards + (all.length && !q ? `<button class="add" onclick="openExisting()"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><b>Open Project Folder…</b></button>` : "");
    $("projEmpty").innerHTML = !all.length
      ? `<div class="empty"><h2>No Projects Yet</h2><p class="muted">Drop in a tutorial and the Studio cuts it into short clips you can review here.</p><div class="row" style="justify-content:center"><button class="primary" onclick="$('fileInput').click()">Browse Files…</button><button onclick="openExisting()">Open Project Folder…</button></div></div>`
      : !list.length ? `<div class="empty"><h2>No Matches for “${esc($("q").value.trim())}”</h2><button onclick="clearSearch()">Clear Search</button></div>` : "";
  }
  function clearSearch() { $("q").value = ""; filterChanged(); $("q").focus(); }

  let menuId = null;
  function openMenu(ev, id) {
    menuId = id;
    const m = $("menu"), b = ev.currentTarget.getBoundingClientRect(), p = state.projects.find(x => x.id === id);
    $("menuFolder").classList.toggle("hidden", !p.exists);
    m.showPopover();
    m.style.top = Math.min(b.bottom + 4, innerHeight - m.offsetHeight - 8) + "px";
    m.style.left = Math.max(8, b.right - m.offsetWidth) + "px";
    m.querySelector("button:not(.hidden)").focus();
  }
  async function menuDo(what) {
    $("menu").hidePopover();
    const p = state.projects.find(x => x.id === menuId);
    if (!p) return;
    if (what === "folder") return showFolder(p.id);
    state.projects = state.projects.filter(x => x !== p); renderProjects();
    const { data } = await postJson("/api/hub/forget", { id: p.id });
    if (!data.ok) { toast(data.error || "That project wasn't removed. Try again.", { kind: "err" }); refresh(); return; }
    toast(`Removed ${projName(p)} from the list. Its files are still on disk.`, p.exists ? { action: "Undo", run: async () => {
      await postJson("/api/hub/open", { project_json_path: p.path, last_opened: p.last_opened }); refresh(); } } : {});
  }
  async function showFolder(id) { const { data } = await postJson("/api/hub/reveal", { id }); if (!data.ok) toast(data.error, { kind: "err" }); }
  async function refresh() { state = await (await api("/api/hub/state")).json(); renderProjects(); }
  function openExisting() { $("openErr").classList.add("hidden"); $("openDlg").showModal(); $("openPath").focus(); }
  const unquote = s => s.trim().replace(/^"|"$/g, "");
  async function submitOpen(ev) {
    ev.preventDefault();
    const { data } = await postJson("/api/hub/open", { project_json_path: unquote($("openPath").value) });
    if (data.ok) { location.href = data.url; return; }
    $("openErr").textContent = data.error; $("openErr").classList.remove("hidden"); $("openPath").focus();
  }

  /* ---------- new project form ---------- */
  const size = mb => mb >= 1024 ? (mb / 1024).toFixed(1) + "\u00a0GB" : Math.max(1, Math.round(mb)) + "\u00a0MB";
  function renderVideos(selectPath) {
    const sel = $("videoSelect"), vids = (state.videos && state.videos.videos) || [], keep = selectPath || sel.value;
    sel.innerHTML = (vids.length ? "" : `<option value="">No videos in your folder yet</option>`)
      + vids.map(v => `<option value="${esc(v.path)}">${esc(v.filename)} · ${size(v.size_mb)}</option>`).join("") + `<option value="other">Somewhere Else…</option>`;
    if (keep && [...sel.options].some(o => o.value === keep)) sel.value = keep;
    videoChanged(true);
  }
  function videoChanged(quiet) {
    const other = $("videoSelect").value === "other";
    $("videoPath").classList.toggle("hidden", !other);
    if (other && quiet !== true) $("videoPath").focus();
    fieldError("video", "");
  }
  function fieldError(which, msg) {
    const el = $(which === "video" ? "videoErr" : "formErr");
    el.textContent = msg; el.classList.toggle("hidden", !msg);
    if (which === "video") for (const f of ["videoSelect", "videoPath"]) { $(f).setAttribute("aria-invalid", !!msg); $(f).setAttribute("aria-describedby", "videoErr"); }
  }
  const SHAPES = { "9:16": "Vertical, for Shorts, Reels and TikTok", "4:5": "Tall, for Instagram and Facebook feeds", "1:1": "Square, for feed posts", "16:9": "Wide, for websites and condensed edits" };
  const shape = () => (document.querySelector("#aspect :checked") || {}).value;
  function shapeNote() { $("aspectNote").textContent = SHAPES[shape()] || ""; }
  function renderForm() {
    const d = state.defaults || {}, limits = d.duration_limits || {}, picked = new Set(d.target_platforms || []);
    if (!shape()) (document.querySelector(`#aspect input[value="${d.aspect || "9:16"}"]`) || {}).checked = true;
    shapeNote();
    if (!$("platforms").children.length) {
      $("platforms").innerHTML = Object.keys(limits).map(n => `<label class="chip"><input type="checkbox" class="pf" value="${esc(n)}" ${picked.has(n) ? "checked" : ""}>${esc(n)}<span class="end mono">${clock(limits[n])}</span></label>`).join("")
        + `<label class="chip"><input type="checkbox" class="pf" value="Custom" ${picked.has("Custom") ? "checked" : ""}>Custom</label>`;
      $("customMax").value = d.custom_max_sec ?? "";
    }
    maxNote(); updatePlannerNote();
  }
  $("aspect").addEventListener("change", shapeNote);
  $("platforms").addEventListener("change", e => { maxNote(); if (e.target.value === "Custom" && e.target.checked) $("customMax").focus(); });
  const pickedPlatforms = () => [...document.querySelectorAll(".pf:checked")].map(b => b.value);
  const customSec = () => $("customMax").value.trim() === "" ? null : Number($("customMax").value.trim());
  function maxNote() {
    const picked = pickedPlatforms(), limits = state.defaults.duration_limits || {};
    $("customRow").classList.toggle("hidden", !picked.includes("Custom"));
    const found = picked.map(p => [p, p === "Custom" ? customSec() : limits[p]]).filter(x => x[1]).sort((a, b) => a[1] - b[1]);
    $("maxNote").innerHTML = found.length ? `Longest clip allowed: <b class="num" style="color:var(--text);font-weight:500">${clock(found[0][1])}</b>` : "No length limit. Pick a platform to set one.";
  }
  let plannerTouched = false;
  function plannerChanged() { plannerTouched = true; updatePlannerNote(); }
  function updatePlannerNote() {
    const m = state.model || {}, preset = (state.presets || {})[m.preset] || {}, none = m.kind === "none";
    if (!plannerTouched || none) $("plannerChoice").value = none ? "auto" : "model";
    $("plannerChoice").options[0].disabled = none;
    const auto = none || $("plannerChoice").value === "auto";
    $("instructionsField").classList.toggle("hidden", auto);
    $("plannerNote").innerHTML = auto
      ? `Clips are split at natural pauses.${none ? ` <a href="#mPreset" onclick="focusKey(event)">Add an AI model</a> to get titled, step-by-step clips.` : ""}`
      : `Clips are chosen by <span translate="no" style="color:var(--text)">${esc(m.model || preset.model || preset.label)}</span>.`;
  }

  const drop = $("drop"), fileInput = $("fileInput");
  fileInput.addEventListener("change", () => { if (fileInput.files[0]) uploadFile(fileInput.files[0]); fileInput.value = ""; });
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => { const f = e.dataTransfer.files[0]; if (f) uploadFile(f); });
  ["dragover", "drop"].forEach(ev => window.addEventListener(ev, e => e.preventDefault()));  // a missed drop must not navigate away

  function uploadFile(file) {
    if (uploading) { toast("One video is still copying. Drop the next one when it's done."); return; }
    const bar = $("uploadBar"), fill = bar.firstElementChild;
    const done = (title, text) => { uploading = false; bar.classList.add("hidden"); $("dropTitle").textContent = title; $("dropSub").textContent = text; };
    uploading = true; bar.classList.remove("hidden"); fill.style.transform = "scaleX(0)";
    $("dropTitle").textContent = `Copying ${file.name}…`; $("dropSub").textContent = "";
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/hub/upload");
    if (TOKEN) xhr.setRequestHeader("X-Studio-Token", TOKEN);
    xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
    xhr.upload.onprogress = e => {
      if (!e.lengthComputable) return;
      fill.style.transform = `scaleX(${e.loaded / e.total})`; bar.setAttribute("aria-valuenow", Math.round(100 * e.loaded / e.total));
      $("dropSub").textContent = `${size(e.loaded / 1048576)} of ${size(e.total / 1048576)}`;
    };
    xhr.onload = async () => {
      let data = {}; try { data = JSON.parse(xhr.responseText); } catch (e) {}
      if (xhr.status !== 200 || !data.ok) { done("That File Didn't Copy", data.error || `Error ${xhr.status}. Try again.`); return; }
      state = await (await api("/api/hub/state")).json(); renderVideos(data.path);
      done(`Added ${file.name}`, "It's selected below and ready to go.");
    };
    xhr.onerror = () => done("That File Didn't Copy", "The connection dropped. Try again.");
    xhr.send(file);
  }

  document.addEventListener("keydown", e => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && $("formView") && $("formView").contains(document.activeElement)) { e.preventDefault(); $("formView").requestSubmit(); }
  });
  async function createProject(ev) {
    ev.preventDefault(); fieldError("video", ""); fieldError("form", "");
    if (uploading) { fieldError("form", "Your video is still copying. Make clips when it's done."); return; }
    const other = $("videoSelect").value === "other", video = other ? unquote($("videoPath").value) : $("videoSelect").value;
    const bad = msg => { fieldError("video", msg); (other ? $("videoPath") : $("videoSelect")).focus(); };
    if (!video) return bad(other ? "Enter the full path to a video." : "Drop in a video, or choose Somewhere Else.");
    const picked = pickedPlatforms(), cm = customSec();
    if (picked.includes("Custom") && cm !== null && !(cm >= 5)) { fieldError("form", "Custom Max needs at least 5 seconds. Leave it empty for no limit."); $("customMax").focus(); return; }
    const clips = Number($("maxClips").value.trim());
    if (!(clips >= 1 && clips <= 40)) { $("more").open = true; fieldError("form", "Max Clips needs a number from 1 to 40."); $("maxClips").focus(); return; }
    const body = { video_path: video, aspect: shape(), target_platforms: picked, custom_max_sec: picked.includes("Custom") ? cm : null,
      focus: $("focus").value, max_clips: Math.round(clips), planner: $("plannerChoice").value, instructions: $("instructions").value.trim() };
    await busy($("createBtn"), "Starting…", async () => {
      const { res, data } = await postJson("/api/hub/new", body);
      if (res.status !== 202) { if (data.field === "video") bad(data.error); else fieldError("form", data.error); return; }
      startPolling(); await pollJob(); jobStarted();
    });
  }

  /* ---------- the job: running, done, error ---------- */
  function jobStarted() { $("newTitle").focus({ preventScroll: true }); if ($("newCard").getBoundingClientRect().top < 0) $("newCard").scrollIntoView(); }
  const getJob = async () => (await (await api("/api/hub/job")).json()).job;
  function startPolling() { clearInterval(polling); polling = setInterval(pollJob, 1000); }
  async function pollJob() {
    let job; try { job = await getJob(); } catch (e) { return; }
    state.job = job; showJob(job);
    if (!job.running) { clearInterval(polling); if (job.result) refresh(); }
  }
  async function newAgain() {
    sessionStorage.setItem("dismissedJob", (await getJob()).id || ""); lastShape = "";
    $("jobView").classList.add("hidden"); $("formView").classList.remove("hidden");
    $("newTitle").textContent = "New Project"; document.title = "Projects · Step Shorts Studio"; $("videoSelect").focus();
  }
  async function retry(btn, planner) {
    await busy(btn, "Starting…", async () => {
      const { res, data } = await postJson("/api/hub/retry", planner ? { planner } : {});
      if (res.status !== 202) { toast(data.error, { kind: "err" }); return; }
      startPolling(); await pollJob(); jobStarted();
    });
  }
  async function cancelJob() {
    if (!(await ask({ title: "Cancel This Job?", body: "A finished transcript is kept, so you can pick up from there.", action: "Cancel Job", keep: "Keep Going", danger: true }))) return;
    await postJson("/api/hub/cancel"); pollJob();
  }
  function focusKey(ev) {
    if (ev) ev.preventDefault();
    $("modelCard").scrollIntoView({ block: "center" });
    ($("mKeyRow").classList.contains("hidden") ? $("mPreset") : $("mKey")).focus({ preventScroll: true });
  }

  let lastShape = "", liveStage = "";
  function showJob(job) {
    // While running, only the numbers change; rebuild the card when its structure does.
    const key = [job.id, job.running, !!job.error, !!job.result, job.cancelled, (job.stages || []).map(s => s.state).join()].join("|");
    const stages = job.stages || [], active = stages.find(s => s.state === "active");
    $("formView").classList.add("hidden"); $("jobView").classList.remove("hidden");
    if (key !== lastShape) {
      const logOpen = $("jobLog") && $("jobLog").closest("details").open;
      $("jobView").innerHTML = job.running ? runningHtml(job) : job.result ? doneHtml(job) : errorHtml(job);
      if (logOpen && $("jobLog")) $("jobLog").closest("details").open = true;
      $("newTitle").textContent = job.running ? "Making Clips" : job.result ? "Clips Ready" : job.cancelled ? "Job Cancelled" : "Job Stopped";
      document.title = $("newTitle").textContent + " · Step Shorts Studio";
      lastShape = key;
    }
    if ($("jobLog")) $("jobLog").textContent = (job.log || []).join("\n");
    if (!job.running) {
      if (liveStage !== job.id) { liveStage = job.id; $("jobLive").textContent = job.result ? `${job.result.clips} clips ready` : job.error ? "" : "Cancelled"; }
      return;
    }
    $("jobElapsed").textContent = clock(job.elapsed || 0);
    $("jobBar").style.transform = `scaleX(${(job.percent || 0) / 100})`; $("jobBar").parentElement.setAttribute("aria-valuenow", Math.round(job.percent || 0));
    $("jobMsg").textContent = detailLine(job, active);
    if (active) $("st-" + active.key).textContent = active.detail || "";
    if (active && liveStage !== active.label) { liveStage = active.label; $("jobLive").textContent = active.label; }
  }
  function detailLine(job, active) {
    if (job.message === "Cancelling…") return "Cancelling after the current step…";
    if (!active || active.key !== "transcribe") return { inspect: "Reading the file…", clean: "Removing background noise…", scenes: "Looking for camera cuts…", plan: "Choosing the moments…", render: "Adding captions and badges…" }[(active || {}).key] || "Working…";
    if (!job.transcribed_sec || !job.duration_sec) return "The first run downloads the speech model…";
    const took = job.elapsed - (active.started - job.started_at), left = took * (job.duration_sec - job.transcribed_sec) / job.transcribed_sec;
    return `${clock(job.transcribed_sec)} of ${clock(job.duration_sec)}` + (took > 8 ? (left < 60 ? " · under a minute left" : ` · about ${Math.round(left / 60)} min left`) : "");
  }
  const STAGE = { done: ["var(--green)", "check", "done"], active: ["var(--blue)", "spin", "in progress"], failed: ["var(--red)", "cross", "stopped here"], todo: ["#777", "todo", "waiting"] };
  const stageList = job => `<ol class="stages">${(job.stages || []).map(s => `<li style="${s.state === "todo" ? "color:var(--muted)" : ""}">
      <span style="display:flex;color:${STAGE[s.state][0]}">${ICON[STAGE[s.state][1]]}</span><span>${esc(s.label)}<span class="sr">, ${STAGE[s.state][2]}</span></span>
      <span class="d mono" id="st-${s.key}">${esc(s.detail || (s.seconds != null ? clock(s.seconds) : ""))}</span></li>`).join("")}</ol>`;
  const jobMeta = job => `<p class="muted" style="overflow-wrap:anywhere"><span translate="no" style="color:var(--text)">${esc(job.video)}</span>${job.duration_sec ? ` · <span class="num">${clock(job.duration_sec)}</span>` : ""} · ${esc(job.aspect)}${job.max_sec ? ` · max <span class="num">${clock(job.max_sec)}</span>` : ""}</p>`;
  const logBox = `<details><summary>Show Log</summary><div><div class="log mono" id="jobLog" tabindex="0" role="log" aria-live="off" aria-label="Job log"></div></div></details>`;
  function runningHtml(job) {
    return jobMeta(job) + stageList(job)
      + `<div><div class="meter" role="progressbar" aria-label="Overall progress" aria-valuemin="0" aria-valuemax="100"><div id="jobBar" style="transform:scaleX(${(job.percent || 0) / 100})"></div></div>
         <p class="muted small num" style="display:flex;justify-content:space-between;gap:12px;margin-top:8px"><span id="jobMsg"></span><span class="mono"><span class="sr">Elapsed </span><span id="jobElapsed"></span></span></p></div>
         <div class="clips" aria-hidden="true" style="overflow:hidden">${[60, 45, 52].map(w => `<div class="skel"><i style="width:16px"></i><i style="width:${w}%"></i><i style="width:28px;margin-left:auto"></i></div>`).join("")}</div>
         <div style="display:flex;gap:8px"><button class="primary big" disabled style="flex:1">${ICON.spin}Making Clips…</button><button class="big" onclick="cancelJob()">Cancel Job…</button></div>` + logBox;
  }
  function doneHtml(job) {
    const r = job.result, items = r.items || [], long = items.filter(c => c.too_long), failed = items.filter(c => c.error && !c.too_long), ok = items.filter(c => !c.error);
    const link = c => esc(r.url + "#clip=" + encodeURIComponent(c.clip_id || "")), notes = [r.notes, ...(r.warnings || [])].filter(Boolean);
    return jobMeta(job)
      + `<div class="row"><span class="pill ${failed.length ? "t-red" : long.length ? "t-amber" : "t-green"}"><span class="num">${ok.length} of ${items.length} Rendered</span></span><span class="muted small">in <span class="num">${clock(job.elapsed)}</span>, planned by <span translate="no">${esc(r.planner)}</span></span></div>`
      + `<ul class="clips">${items.map(c => `<li><a href="${link(c)}"><span class="mono muted" style="font-size:12px;width:24px">${c.category === "tip" ? "T" : ""}${c.number}</span><span class="t">${esc(c.title)}</span>${c.error ? `<span class="small" style="color:var(--redtext)">${c.too_long ? "Too Long" : "Failed"}</span>` : ""}<span class="mono muted" style="font-size:12px">${clock(c.seconds)}</span></a></li>`).join("")}</ul>`
      + (long.length ? note("warn", `${plural(long.length, "Clip")} Skipped: Too Long`, `<span>${long.length === 1 ? `“${esc(long[0].title)}” runs ${clock(long[0].seconds)}, over your ${clock(job.max_sec)} max.` : `They run over your ${clock(job.max_sec)} max.`}</span><a href="${link(long[0])}">Trim in Review Studio</a>`) : "")
      + (failed.length ? note("err", `${plural(failed.length, "Clip")} Didn't Render`, `<span>${esc(failed[0].error.split("\n")[0])}</span><a href="${link(failed[0])}">Open in Review Studio</a>`) : "")
      + (notes.length ? `<details><summary>Notes From This Run (${notes.length})</summary><div class="small muted" style="display:flex;flex-direction:column;gap:6px;overflow-wrap:anywhere">${notes.map(t => `<p>${esc(t)}</p>`).join("")}</div></details>` : "")
      + `<a class="btn primary big" href="${esc(r.url)}">Open in Review Studio</a><div class="two" style="gap:8px"><button onclick="showFolder('${r.id}')">Show Folder</button><button onclick="newAgain()">New Project</button></div>`;
  }
  function errorHtml(job) {
    const at = k => ((job.stages || []).find(s => s.key === k) || {}).state, saved = at("scenes") === "done", planFailed = at("plan") === "failed";
    const preset = (state.model || {}).preset, who = preset === "custom" ? "Your Model Server" : esc((((state.presets || {})[preset] || {}).label || "The AI Model").split(" (")[0]);
    const again = planFailed ? "Retry Planning" : saved ? "Retry Rendering" : "Try Again", kept = saved ? " Your transcript is saved, so retrying is quick." : "";
    if (job.cancelled) return jobMeta(job) + stageList(job) + `<p class="muted small">Nothing was added to your projects.${kept}</p><button class="primary big" onclick="retry(this)">${saved ? "Continue" : "Start Again"}</button><button onclick="newAgain()">New Project</button>`;
    const auth = job.error_code === "auth", fix = auth || job.error_code === "model";
    const title = { auth: `${who} Needs a Working API Key`, model: "Choose a Different Model", offline: `Couldn't Reach ${who}`, rate: `${who} Is Busy` }[job.error_code] || "The Clips Weren't Made";
    return jobMeta(job) + `<div role="alert">${note("err", title, `<span>${esc(job.error.replace(/ — check it in Studio.*$/, "."))}${kept}</span>`)}</div>` + stageList(job)
      + (fix ? `<button class="primary big" onclick="focusKey()">${auth ? "Update API Key" : "Change Model"}</button><button onclick="retry(this)">${again}</button>` : `<button class="primary big" onclick="retry(this)">${again}</button>`)
      + (planFailed && !job.auto_planner ? `<button onclick="retry(this,'auto')">Plan Without AI</button><p class="muted small">Plan Without AI splits clips at natural pauses. No key needed.</p>` : "")
      + `<button class="ghost" onclick="newAgain()">Change Settings</button>` + logBox;
  }

  /* ---------- AI model ---------- */
  function renderModel() {
    const m = state.model;
    $("mPreset").innerHTML = Object.entries(state.presets).map(([k, p]) => `<option value="${k}">${esc(p.label)}</option>`).join("");
    $("mPreset").value = m.preset; $("mUrl").value = m.base_url || ""; $("mModel").value = m.model || ""; $("mEffort").value = m.effort || "medium";
    presetChanged(true); keyStatus(m);
  }
  function presetChanged(initial) {
    const key = $("mPreset").value, p = state.presets[key], kind = p.kind, local = ["ollama", "lmstudio"].includes(key);
    $("mUrlRow").classList.toggle("hidden", kind !== "openai_compatible");
    $("mModelRow").classList.toggle("hidden", kind === "none");
    $("mEffortRow").classList.toggle("hidden", kind !== "anthropic");
    $("mKeyRow").classList.toggle("hidden", kind === "none" || local);
    $("testBtn").classList.toggle("hidden", kind === "none");
    $("mUrl").placeholder = (p.base_url || "https://example.com/v1") + "…";
    $("mModel").placeholder = (p.model || (key === "ollama" ? "llama3.3" : "Pick from List Models")) + "…";
    $("mKey").placeholder = key === "anthropic" ? "sk-ant-…" : "Paste a key…";
    if (initial === true) return;
    $("mUrl").value = ""; $("mModel").value = ""; $("mModelList").innerHTML = ""; $("mMsg").innerHTML = "";
    keyStatus(state.model.preset === key ? state.model : { preset: key, unknown: true });
  }
  function keyStatus(m) {
    const where = { keychain: "saved in your system keychain", file: "saved in the Studio config folder" };
    $("removeKeyBtn").classList.toggle("hidden", !(m.has_key && where[m.source]));
    $("mKeyStatus").innerHTML = m.unknown ? "If you've saved a key for this provider before, it's used again."
      : m.has_key ? `<span style="color:var(--green);display:inline-flex;vertical-align:-3px">${ICON.check}</span> Key ${esc(where[m.source] || `from the ${m.source.replace("env:", "")} environment variable`)}${m.hint ? `, ends in <span class="mono" translate="no">${esc(m.hint)}</span>` : ""}.`
      : m.preset === "anthropic" ? `No key saved. Paste one from the Claude Console, or run <span class="mono" translate="no">ant auth login</span>.`
      : "No key saved. Yours goes to the system keychain, never into project files.";
  }
  const modelBody = () => ({ preset: $("mPreset").value, base_url: $("mUrl").value.trim(), model: $("mModel").value.trim(), effort: $("mEffort").value });
  const modelMsg = (kind, title, text) => { $("mMsg").innerHTML = note(kind, esc(title), text ? `<span>${esc(text)}</span>` : ""); };
  async function storeModel() {
    const body = modelBody(), key = $("mKey").value.trim();
    if (key) body.api_key = key;
    const { data } = await postJson("/api/hub/model_settings", body);
    if (!data.ok) { modelMsg("err", "Not Saved", data.error); return null; }
    $("mKey").value = ""; state.model = data; keyStatus(data); updatePlannerNote();
    return data;
  }
  async function saveModel(ev) {
    ev.preventDefault();
    await busy($("saveBtn"), "Saving…", async () => {
      const d = await storeModel();
      if (d) modelMsg("ok", d.stored ? "Model & API Key Saved" : "Model Saved", d.kind === "none" ? "Clips will be split at pauses." : d.stored === "file" ? "No system keychain was found, so the key is in the Studio config folder." : "");
    });
  }
  async function clearKey() {
    if (!(await ask({ title: "Remove This API Key?", body: "The Studio forgets the key. You can paste it again at any time.", action: "Remove Key", danger: true }))) return;
    const { data } = await postJson("/api/hub/model_settings", { ...modelBody(), clear_api_key: true });
    if (!data.ok) { modelMsg("err", "Not Removed", data.error); return; }
    state.model = data; keyStatus(data); updatePlannerNote(); modelMsg("ok", "API Key Removed");
  }
  async function testModel() {
    await busy($("testBtn"), "Testing…", async () => {
      if (!(await storeModel())) return;
      const { data } = await postJson("/api/hub/model_test", {});
      const text = (data.message || data.error || "").replace(/^Connected — /, "");
      modelMsg(data.ok ? "ok" : "err", data.ok ? "Connected" : data.code === "auth" ? "That Key Didn't Work" : "Check This Model", text + (data.ok && data.ms ? ` Answered in ${data.ms}\u00a0ms, no tokens used.` : ""));
      if (data.models) fillModels(data.models);
    });
  }
  async function loadModels() {
    await busy($("listBtn"), "Loading…", async () => {
      if (!(await storeModel())) return;
      const data = await (await api("/api/hub/models")).json();
      if (!data.ok) { modelMsg("err", "Couldn't List Models", data.error); return; }
      fillModels(data.models); modelMsg("ok", plural(data.models.length, "Model") + " Found", "Pick one in the Model box, then save."); $("mModel").focus();
    });
  }
  function fillModels(ids) { $("mModelList").innerHTML = ids.map(i => `<option value="${esc(i)}">`).join(""); }

  async function stopStudio() {
    const running = state && state.job && state.job.running;
    if (!(await ask({ title: "Stop the Studio?", body: (running ? "The job in progress will be lost. " : "") + "Open the desktop shortcut to start it again.", action: "Stop Studio", danger: true }))) return;
    clearInterval(polling); await postJson("/api/hub/shutdown", {});
    endScreen("Studio Stopped", "Start it again with the desktop shortcut, or run <code class=mono>step-shorts-cli studio</code>.");
  }
  load();
</script>
</body>
</html>
"""
