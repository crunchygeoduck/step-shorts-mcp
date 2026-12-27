# step-shorts-mcp

A local **MCP server**, CLI and browser **Studio** that turn long tutorial, how-to and hands-on demo videos (ovens, grills, appliances, workshop builds, phone footage) into self-contained **short-form clips**.

From one long video you get:

- **Shorts** in 9:16 (Shorts / Reels / TikTok), 4:5, 1:1 or 16:9, with burned-in word-highlighted captions, a step badge and your branding
- A chaptered **condensed edit** and frame-accurate **16:9 website clips**
- An **upload kit** (titles, descriptions, hashtags, YouTube chapters)
- A **`review.html`** gallery and a **`timeline.fcpxml`** rough cut for DaVinci Resolve / Premiere

Everything runs on your machine. The AI client is the brain:

- In **Claude Desktop** or **Claude Code**, it uses your existing Claude subscription (no API fees).
- The same MCP server works in **Antigravity**.
- The **Studio** works without any of them, with the AI model of your choice or none at all.

## Contents

- [Install](#install)
- [Step Shorts Studio](#step-shorts-studio-no-claude-desktop-needed)
- [Use it in Claude Desktop](#use-it-in-claude-desktop)
- [What it does](#what-it-does)
- [`brand.json` reference](#brandjson-reference)
- [Command line](#command-line)
- [Security](#security)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## Install

**Prerequisite:** **FFmpeg** on `PATH` (`winget install Gyan.FFmpeg` on Windows, `brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Debian/Ubuntu). A full build is needed for HDR sources.

### Option A: `uvx`, no clone *(fastest if you have [uv](https://docs.astral.sh/uv/))*

1. Add the server to `%APPDATA%\Claude\claude_desktop_config.json` (Windows) or `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):

   ```json
   {
     "mcpServers": {
       "step-shorts": {
         "command": "uvx",
         "args": [
           "--from",
           "step-shorts-mcp[studio] @ git+https://github.com/crunchygeoduck/step-shorts-mcp.git",
           "step-shorts-mcp"
         ]
       }
     }
   }
   ```

   For Claude Code: `claude mcp add step-shorts -- uvx --from "step-shorts-mcp[studio] @ git+https://github.com/crunchygeoduck/step-shorts-mcp.git" step-shorts-mcp`

2. Create your brand profile and edit it:

   ```bash
   uvx --from "git+https://github.com/crunchygeoduck/step-shorts-mcp.git" step-shorts-cli init-brand
   ```

   It prints where the file was written (your per-user config folder, which is searched automatically).

3. Quit and reopen Claude Desktop.

The URL above follows `main`. To stay on one release, add its tag to the end: `...step-shorts-mcp.git@<tag>`.

> **Microsoft Store (MSIX) Claude Desktop on Windows** reads its config from
> `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude\claude_desktop_config.json`, not `%APPDATA%\Claude`.
> `setup.ps1` updates both.

### Option B: clone + setup script *(best if you want to edit the code)*

```bash
git clone https://github.com/crunchygeoduck/step-shorts-mcp.git
cd step-shorts-mcp
```

- **Windows (PowerShell):** `.\setup.ps1`
  If Windows says running scripts is disabled: `powershell -ExecutionPolicy Bypass -File .\setup.ps1`
- **macOS / Linux:** `chmod +x setup.sh && ./setup.sh`

The script creates `.venv`, installs the package with the Studio extras (plus the CUDA runtime if you have an NVIDIA GPU), writes `brand.json` from the bundled template, registers `step-shorts` in Claude Desktop and adds a **Step Shorts Studio** shortcut. Then edit `brand.json` and **quit and reopen Claude Desktop**. To update later: `git pull`.

### Optional extras

| Extra | Adds | Without it |
|---|---|---|
| `studio` | Claude as a Studio planner (`anthropic`), API keys in the OS keychain (`keyring`) | The Studio still runs: OpenAI-compatible models and the automatic split work, and keys are kept in a user-only file |
| `gpu` | CUDA 12 runtime for NVIDIA GPU transcription | Transcription runs on CPU with a smaller model |

### Where `brand.json` is found

1. `STEP_SHORTS_BRAND` environment variable (set it in the MCP config `env` block)
2. The repo root (local clone / `pip install -e .`)
3. Your per-user config folder: `%APPDATA%\step-shorts\brand.json` (Windows) or `~/.config/step-shorts/brand.json`
4. The current working directory

Every tool also accepts an explicit `brand_json_path`.

## Step Shorts Studio (no Claude Desktop needed)

Double-click **Step Shorts Studio** on your desktop (created by the setup script or `step-shorts-cli shortcut`), or run `step-shorts-studio` / `step-shorts-cli studio`. It opens one local web app:

- **Projects**: every project, with a preview, clip counts and what's ready to upload. Open one to review, edit, approve, re-render and export.
- **New project**: drop a video (it's copied into your `videos_dir`) or pick one, choose the output shape and target platforms, and click **Make clips**. It transcribes, plans the clips with your AI model and renders them. **Cancel** stops the running FFmpeg work straight away.
- **AI model**: **Anthropic Claude**, **OpenAI**, **Google Gemini**, **OpenRouter**, **Groq**, a local model in **Ollama** or **LM Studio**, or any OpenAI-compatible server. Or pick **No AI model** for an automatic split at pauses that covers the whole video. **List models** and **Test connection** check the key and model without spending tokens.
- **Install app**: in Chrome or Edge, click **Install App** to give the Studio its own window and taskbar icon.

Stop it with **Stop Studio** or `step-shorts-cli review-stop`.

## Use it in Claude Desktop

1. Open the MCP prompt menu and pick **`edit_tutorial_into_shorts`** (leave `video_path` blank to use the newest video in your `videos_dir`).
2. Claude transcribes, detects scene cuts and pauses, and looks at a keyframe contact sheet.
3. Review the proposed **Core Steps** (`STEP N`) and **Pro-Tips** (`PRO TIP N`). Each shows its first sentence, last sentence and any jump cuts.
4. Reply with tweaks or say *"Render them!"*.
5. Ask Claude to **open the Studio** (`launch_review_ui`) to watch, approve and tweak clips, or open **`review.html`**, or import **`timeline.fcpxml`** into your editor.

## What it does

### Finding and analysing footage

- **No path copy-pasting.** `list_videos` reads your `videos_dir`, so you can say *"edit the newest video in my folder."*
- **Claude sees the video.** `analyze_video`, `extract_keyframes` and `preview_rendered_clip` return images. Contact sheets put frames just after each scene cut (labelled `CUT`) and carry a 0–1 ruler for reading crop positions.
- **Accurate local transcription.** `model_size="auto"` uses `large-v3-turbo` on an NVIDIA GPU and `small` on CPU, falling back to CPU if CUDA fails.
- **Factory speech isolation (`clean_speech`).** Optional bridge to [`crunchygeoduck/speech-isolator`](https://github.com/crunchygeoduck/speech-isolator). If it isn't available the FFmpeg `afftdn` fallback is used and a `warning` says so.

### Editing

- **Jump cuts.** `segments: [[s1, e1], [s2, e2]]` stitches ranges into one clip, with 15 ms de-click fades and audio pinned to each segment so lip sync never drifts.
- **Never cuts mid-word.** Edges inside a spoken word move to the nearest gap (`snapped_edges`; turn off with `snap_to_words: false`).
- **Hands-on footage tools.** `zoom`, animated `crop_keyframes` that pan to follow the action, `callouts` for on-screen specs, per-segment fast-forward (`[start, end, 4]`), and `tighten_pauses_sec`, which cuts silent pauses unless something is happening on screen.
- **Phone and camera sources.** Rotation, non-square pixels, HDR (tone-mapped to SDR) and one-sided lapel mics are detected and fixed.
- **Any shape.** `9:16`, `4:5`, `1:1` or `16:9`, each with its own layout and platform safe zones.

### Rendering

- **Incremental.** `project.json` is editable; `render_project` re-renders only what changed. A failing clip is reported in `failed_clips` without aborting the batch.
- **Strict input.** Unknown step or style fields are rejected, so a misspelled name is reported instead of silently ignored. A range that starts after the end of the video fails that clip with a readable message; one that runs slightly past the end is trimmed.
- **Encoder.** `encoder: "auto"` uses NVENC when a test encode succeeds on this machine, else libx264. The Studio uses `auto`. The number of clips rendered at once is chosen for the machine unless you set `max_workers`.
- **Broadcast audio.** EBU R128 normalisation to -14 LUFS with a true-peak limiter.
- **Web-safe 16:9 clips.** Lossless stream copy when possible, otherwise a CRF 18 re-encode (`landscape_mode` records which).
- **Automatic QA.** Loudness, true peak, black or frozen picture, A/V mismatch and duration are checked on every clip (`qa_issues`).
- **Length limits.** Pick target platforms (or a custom max) and over-length clips are flagged, not rendered and never exported.

### Reviewing and publishing

- **Review Studio.** Three panes: clips by status, preview with real audio waveforms, and an inspector for cuts, titles, framing and captions. Keyboard: Space play, ←/→ seek, ↑/↓ change clip, `[` `]` set start/end, S split, A approve & next, R render, `?` for the full list.
- **Export Ready.** Copies only approved, up-to-date clips into `ready_to_upload/` with an upload kit.
- **Condensed edit.** `render_condensed` joins the clips into one video with chapter markers.
- **Upload kit.** `upload_kit.csv` / `.json` and `youtube_chapters.txt`.
- **Titles in any script.** CJK, Cyrillic, Arabic, Indic and Thai titles fall back to an installed system font.

### Diagnostics

- **Setup doctor.** `check_setup` / `step-shorts-cli doctor` checks the FFmpeg build, NVENC, the Whisper device, `brand.json` and fonts.
- **Readable errors.** Tools report the real failure (FFmpeg stderr, validation problems) so Claude can fix and retry.

## `brand.json` reference

Create one with `step-shorts-cli init-brand`. Every key is optional.

| Key | Default | What it does |
|---|---|---|
| `brand_name` | `""` | Business name shown at the top of clips |
| `logo_path` | `null` | Transparent PNG shown instead of the name (relative paths resolve from `brand.json`) |
| `videos_dir` | `~/Videos` | Where your raw videos live; used by `list_videos`, downloads and the Studio |
| `bg_color` | `#0F172A` | Canvas colour for `branded_letterbox` |
| `accent_color` | `#F59E0B` | Badge, callout and caption highlight colour |
| `aspect` | `9:16` | Default shape: `9:16`, `4:5`, `1:1` or `16:9` |
| `initial_prompt` | `""` | Glossary given to Whisper (company, product and trade terms) |
| `caption_fixes` | `{}` | Caption corrections, e.g. `{"thermo couple": "thermocouple"}`. Prefer multi-word phrases: a single common word is replaced everywhere |
| `show_step_total` | `false` | Badges read `STEP 3 OF 8` |
| `end_card_text` | `""` | Closing line over the last 2.5 s |
| `tighten_pauses_sec` | `0` | Cut silent pauses this long or longer (try `1.2` for raw footage) |
| `default_hashtags` | `[]` | Added to every clip in the upload kit |
| `duration_limits` | Shorts 180, Reels 180, TikTok 600 | Platform length limits in seconds |
| `target_platforms` | `[]` | Platforms whose limit is enforced, e.g. `["YouTube Shorts", "TikTok"]` or `["Custom"]` |
| `custom_max_sec` | `null` | Max length for `Custom` |
| `auto_clean_speech` | `false` | Run speech isolation before transcribing |
| `speech_isolator_path` | `null` | Path to a local `speech-isolator` folder |
| `speech_isolator_strength` | `50` | 0 = bypass, 100 = maximum |

## Command line

```text
step-shorts-cli init-brand            write a starter brand.json
step-shorts-cli doctor                check FFmpeg, GPU, brand.json and fonts
step-shorts-cli studio                open the Studio (starts it if needed)
step-shorts-cli review <project.json> open one project in the Studio
step-shorts-cli review-stop           stop the Studio
step-shorts-cli rotate-token          replace the Studio sign-in token
step-shorts-cli shortcut              create desktop / Start-menu shortcuts
step-shorts-cli render-project <project.json>
step-shorts-cli condensed <project.json>
```

`step-shorts-cli --help` lists the rest (`download`, `inspect`, `transcribe`, `keyframes`, `render`, ...).

## Security

- The Studio listens only on `127.0.0.1` (port 8765 by default), rejects other `Host` headers and cross-origin writes, and requires a per-user token on every route except a health ping and the static icons and fonts.
- Links the tools print or return carry a **one-time sign-in code** (single use, valid for two minutes), not the token. The browser then keeps a cookie.
- `step-shorts-cli rotate-token` replaces the token and signs every browser out.
- API keys go to the OS keychain when the `studio` extra is installed, otherwise to a user-only file in the config folder. They are never sent back to the browser or written into project files.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ffmpeg not found` or a missing filter | Install a full FFmpeg build, restart the client, run `step-shorts-cli doctor` |
| `setup.ps1` "running scripts is disabled" | `powershell -ExecutionPolicy Bypass -File .\setup.ps1` |
| A render seems stuck | Each FFmpeg process is stopped after 2 hours; change it with `STEP_SHORTS_FFMPEG_TIMEOUT` (seconds, `0` = no limit) |
| The Studio shortcut does nothing | Read `studio_launch_error.log` and `studio.log` in the config folder |
| Claude plans clips with a field that "doesn't exist" | Field names are checked; the error names the unknown field |
| Downloads from YouTube fail | Update `yt-dlp` (`uvx --refresh ...` or `pip install -U yt-dlp`) |

## Development

```bash
pip install -e ".[dev]"      # add ,gpu for CUDA transcription
ruff check .
python -m pytest -q          # unit + Studio API + FFmpeg integration tests
python tests/smoke_test.py   # end-to-end smoke script
```

CI (`.github/workflows/tests.yml`) lints with ruff and runs the suite on Ubuntu (Python 3.10, 3.12, 3.13), Windows and macOS with FFmpeg installed. Changes are recorded in [CHANGELOG.md](CHANGELOG.md); bump `RENDERER_VERSION` in `render.py` whenever rendered output changes.

## License

[MIT](LICENSE). The bundled Inter and Geist fonts are licensed separately under the SIL Open Font License (see `src/step_shorts/fonts/OFL-*.txt`).
