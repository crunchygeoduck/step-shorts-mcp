# step-shorts-mcp

A local **MCP server** (and CLI) that turns long tutorial, how-to and hands-on demo videos (ovens, grills, appliances, workshop builds, phone footage) into self-contained **short-form clips** — 9:16 (Shorts / Reels / TikTok), 4:5, 1:1 or 16:9 — plus a chaptered **condensed edit**, frame-accurate **16:9 website clips**, an **upload kit** (titles, descriptions, hashtags, YouTube chapters), a 1-click **`review.html`** gallery, and a **`timeline.fcpxml`** rough cut for DaVinci Resolve / Premiere.

Because the AI client *is* the brain:
- Run it in **Claude Desktop** or **Claude Code** using an existing **Claude Max** subscription (zero API fees).
- Run the exact same MCP server in **Antigravity**.

## Quick Start (Choose Either Option)

**Prerequisite:** **FFmpeg** on `PATH` (`winget install Gyan.FFmpeg` on Windows, or `brew install ffmpeg` on Mac).

### Option A: Zero-Install `uvx` One-Liner *(Fastest if you have [uv](https://docs.astral.sh/uv/))*
No cloning or `.venv` required—just add this to `%APPDATA%\Claude\claude_desktop_config.json` (Windows) or `~/Library/Application Support/Claude/claude_desktop_config.json` (Mac):

```json
{
  "mcpServers": {
    "step-shorts": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/crunchygeoduck/step-shorts-mcp.git",
        "step-shorts-mcp"
      ],
      "env": {
        "STEP_SHORTS_BRAND": "C:\\Users\\you\\step-shorts\\brand.json"
      }
    }
  }
}
```

*(For Claude Code CLI: `claude mcp add step-shorts -e STEP_SHORTS_BRAND=/path/to/brand.json -- uvx --from git+https://github.com/crunchygeoduck/step-shorts-mcp.git step-shorts-mcp`)*

> **Microsoft Store (MSIX) Claude Desktop on Windows** reads its config from
> `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude\claude_desktop_config.json`, not `%APPDATA%\Claude`.
> `setup.ps1` updates both.

#### Where `brand.json` is found
`uvx` installs live in a cache folder and Claude Desktop launches servers from an unpredictable working directory, so `brand.json` is searched in this order:
1. `STEP_SHORTS_BRAND` environment variable (set it in the MCP config `env` block, as above)
2. The repo root (local clone / `pip install -e .`)
3. Your per-user config folder: `%APPDATA%\step-shorts\brand.json` (Windows) or `~/.config/step-shorts/brand.json`
4. The current working directory

Every tool also accepts an explicit `brand_json_path`.

### Option B: Local Clone + 1-Click Setup Script *(Best if you edit `brand.json`)*
1. **Clone the repo:**
   ```bash
   git clone https://github.com/crunchygeoduck/step-shorts-mcp.git
   cd step-shorts-mcp
   ```
2. **Run the 1-click setup script** (creates `.venv`, installs the CUDA runtime if you have an NVIDIA GPU, copies `brand.example.json` → `brand.json`, and registers `step-shorts` in Claude Desktop with `STEP_SHORTS_BRAND` pointing at it):
   - **Windows (PowerShell):** `.\setup.ps1`
   - **macOS / Linux:** `chmod +x setup.sh && ./setup.sh`
3. **Edit `brand.json` once** with your business name, optional `logo_path`, `videos_dir` (so you never have to copy-paste file paths!), colors, and product glossary—then **quit and reopen Claude Desktop**.

---

## Step Shorts Studio (no Claude Desktop needed)

Double-click **Step Shorts Studio** on your desktop (created by the setup script, or run `step-shorts-cli shortcut`), or run `step-shorts-studio` / `step-shorts-cli studio`. It opens one local web app for everything:

- **Projects** — every project, with a preview, clip counts and what's ready to upload. Open one to review, edit, approve, re-render and export.
- **New project** — drop a video (it's copied into your `videos_dir`) or pick one, choose the output shape and target platforms, and click **Make clips**: it transcribes, plans the clips with your AI model, and renders them.
- **AI model** — plug in any model: **Anthropic Claude** (API key, `ANTHROPIC_API_KEY`, or `ant auth login`), **OpenAI**, **Google Gemini**, **OpenRouter**, **Groq**, a local model in **Ollama** or **LM Studio**, or any other OpenAI-compatible server. Or pick **No AI model** for an automatic split at pauses. **List models** and **Test connection** check the key and model without spending tokens. API keys are kept in your OS keychain (Windows Credential Manager / macOS Keychain / Secret Service) and never shown again or written into project files.
- **Install app** — in Chrome or Edge, click **Install App** in the header to give the Studio its own window, taskbar icon and Start-menu entry.

The Studio runs only on `127.0.0.1` (port 8765 by default). The first link includes a private token; after that a cookie keeps you signed in. Stop it with **Stop Studio** or `step-shorts-cli review-stop`.

## How to Use It in Claude Desktop
1. Click the MCP prompt menu and select **`edit_tutorial_into_shorts`** (leave `video_path` blank to automatically pick the newest video in your `videos_dir`).
2. Claude transcribes, detects scene cuts & pauses, and **visually inspects the keyframe contact sheet** inline.
3. Review the proposed table of **Core Steps** (`STEP N`) and **Pro-Tips** (`PRO TIP N`)—each shows its first sentence, last sentence, and any jump cuts.
4. Reply with any tweaks or say *"Render them!"*.
5. Ask Claude to **open the Review Studio** (`launch_review_ui`) to watch, approve, and tweak clips in your browser—or double-click **`review.html`** for a static gallery, or import **`timeline.fcpxml`** into DaVinci Resolve / Premiere for manual polish.

To pull updates later (Option B), just run `git pull`.

## Key Features

- **Zero Path Copy-Pasting (`list_videos` + `videos_dir`)** — Just ask Claude to *"edit the newest video in my folder."*
- **Inline Visual Inspection** — `analyze_video`, `extract_keyframes`, and `preview_rendered_clip` return images directly to Claude. Contact sheets put frames just after each **scene cut** (labelled `CUT`), fill gaps evenly, and are sized for Claude (JPEG, ≤1568px).
- **Accurate local transcription** — `model_size="auto"` uses **`large-v3-turbo` on an NVIDIA GPU** (CUDA runtime installed by `pip install -e .[gpu]` / the setup scripts) and `small` on CPU, falling back to CPU automatically if CUDA fails.
- **Interactive Local Review Studio (`launch_review_ui` / `step-shorts-cli review`, part of Step Shorts Studio)** — 3-pane browser studio: watch every Short, approve clips, nudge jump-cut timestamps against the source video and **real audio waveforms**, edit titles/badges/framing/caption fixes, and re-render in the background with live progress. Outdated or failed clips are flagged, and **Export Ready** copies only approved, up-to-date clips into `ready_to_upload/`. Each session uses a private `?token=` URL; `launch_review_ui` reuses a running studio for the same project (or picks a free port), and `stop_review_ui` / `step-shorts-cli review-stop` shuts it down.
- **1-Click Visual Review Gallery (`review.html`)** — Static fallback gallery saved in every output folder (shows render errors inline).
- **NLE Timeline Export (`timeline.fcpxml`)** — FCPXML 1.9 rough cut with named chapter markers for DaVinci Resolve, Final Cut Pro, and Adobe Premiere; clip positions are whole-frame exact at 23.976/29.97/59.94.
- **Broadcast Audio Polish** — EBU R128 loudness normalization (`-14 LUFS`, YouTube/TikTok standard) + 15 ms de-click fades on every jump cut. Audio is pinned to each segment's exact length, so lip sync never drifts no matter how many cuts a Short has.
- **Frame-accurate, web-safe 16:9 clips** — lossless stream copy when a single 1.0x H.264 clip starts on a keyframe; otherwise (including AV1/VP9 YouTube sources, which older iPhones can't play) a high-quality (CRF 18) re-encode, so web clips never open on frozen or extra frames. The mode used is recorded per clip (`landscape_mode`).
- **Factory Speech Isolation (`clean_speech`)** — Optional zero-conflict bridge to [`crunchygeoduck/speech-isolator`](https://github.com/crunchygeoduck/speech-isolator) (MossFormer2 48kHz / DeepFilterNet3 trained for factory noise). Point `speech_isolator_path` in `brand.json` to your local `speech-isolator` folder and set `"auto_clean_speech": true`. If it isn't found or fails, the FFmpeg `afftdn` fallback is used **and a `warning` says so**; cached results are keyed by backend + strength + engine, so a fallback result is redone automatically once speech-isolator is available.
- **Never cuts mid-word** — clip and jump-cut edges that land inside a spoken word are moved to the nearest gap between words (reported as `snapped_edges`; turn off with `snap_to_words: false`), and captions only show words you can actually hear.
- **Studio keyboard shortcuts** — Space play, ←/→ seek, ↑/↓ change clip, `[` and `]` set the start and end, S split, V switch between the rendered clip and the source, A approve & next, R render, Ctrl+Z undo, `?` for the full list. Focus a trim handle and ←/→ nudges it 0.1 s.
- **Multi-Segment Jump Cuts & Rock-Steady Captions** — Stitch `segments: [[s1, e1], [s2, e2]]` with strictly non-overlapping, top-anchored `\an8\pos(...)` word-highlighted captions in the bundled **Inter** font (identical on Windows/macOS/Linux).
- **Editable `project.json` + Incremental Re-Render** — Tweak any single clip and call `render_project` to re-render only what changed. A clip that fails is reported in `failed_clips` without aborting the batch; outputs are written atomically, renderer/logo/font changes invalidate the cache, files of renamed/deleted clips are cleaned up, and a project folder still works after you move it. If you forget the transcript, the newest one next to the video is used (or a warning says captions are missing).
- **Any short-form shape (`aspect`)** — `9:16`, `4:5`, `1:1` or `16:9`, each with its own layout. The header sits below the platform's top UI and captions above its bottom UI (toggle the **safe-zone overlay** in the studio monitor; zones use the strictest published values, which are community measurements, not official specs). In 16:9 the title shows for the first 4 s only.
- **Condensed edit (`render_condensed` / `step-shorts-cli condensed`)** — joins the up-to-date clips into one video with embedded chapter markers (lossless stream copy when possible) and writes YouTube-ready chapter lines; changed or failed clips are skipped and listed, never joined stale.
- **Built for hands-on footage** — `zoom` (bigger picture for letterbox/blur, punch-in for crops), animated `crop_keyframes` that pan to follow the action (positions read off the 0–1 ruler on every contact-sheet frame), `callouts` for on-screen specs (`"40 mm cover"`), per-segment fast-forward (`[start, end, 4]`, captions off, sound ducked or muted), and `tighten_pauses_sec`, which cuts silent pauses **unless something is happening on screen** (motion check).
- **Phone & camera sources** — rotated phone video is detected (portrait recordings fill a 9:16 frame instead of being shrunk), non-square pixels are fixed, HDR (HLG/PQ) is tone-mapped to SDR so colours don't wash out, and a lapel mic recorded on one stereo channel is made mono so it plays in both ears.
- **Automatic QA on every clip** — loudness and true peak, black or frozen picture, A/V length mismatch and duration; problems are returned as `qa_issues` and flagged **CHECK** in the studio. Clips longer than the platform limits in `duration_limits` are flagged **TOO LONG** (defaults: YouTube Shorts 180 s, Instagram Reels 180 s, TikTok 600 s — edit them in `brand.json`, platforms change these).
- **Enforced max length (Target Platforms)** — tick YouTube Shorts / Instagram Reels / TikTok and/or **Custom** (your own max in seconds, or blank for no limit) in the studio's Project Settings, or set `target_platforms` / `custom_max_sec` in `brand.json` or the render tool. The strictest selected limit is enforced: over-length clips show their length in red, aren't rendered (the rest still are) and are never exported to `ready_to_upload/`.
- **Upload kit** — `upload_kit.csv` / `.json` per render (and per **Export Ready**): file, title, the step's `description`, its `hashtags` + the brand's `default_hashtags`; plus `youtube_chapters.txt` for the long-form video.
- **Step counter & end card** — `show_step_total` turns badges into `STEP 3 OF 8`; `end_card_text` shows a closing line over the last 2.5 s.
- **Titles in any script** — titles fall back to an installed system font for CJK, Cyrillic, Arabic, Indic, Thai…; characters no font can draw (colour emoji) are removed with a warning instead of rendering as boxes.
- **Setup doctor (`check_setup` / `step-shorts-cli doctor`)** — checks the FFmpeg build (required filters, HDR tone-mapping, NVENC), Whisper device, `brand.json` and fonts. Rendering stops early with an install hint if FFmpeg or a required filter is missing.
- **Readable errors for Claude** — every tool reports the real failure (FFmpeg stderr, validation problems) instead of a generic "Error executing tool", so Claude can fix and retry.

## Development

```bash
pip install -e ".[dev]"      # add ,gpu for CUDA transcription
python -m pytest -q          # unit + Review Studio API + FFmpeg integration tests
python tests/smoke_test.py   # original end-to-end smoke script
```

CI (`.github/workflows/tests.yml`) runs the suite on Ubuntu and Windows with FFmpeg installed.

## License

[MIT](LICENSE). The bundled Inter and Geist fonts are licensed separately under the SIL Open Font License (see `src/step_shorts/fonts/OFL-*.txt`).
