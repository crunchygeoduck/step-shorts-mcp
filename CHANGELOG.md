# Changelog

Notable changes to step-shorts-mcp. Versions follow the `version` in `pyproject.toml`.
`RENDERER_VERSION` (in `render.py`) is noted when it changes, because a bump re-renders every cached clip.

## Unreleased

### Fixed

- A render started from the Review Studio could leave the job marked "running" when saving the project failed (for example `project.json` locked by another program), so every later save and render answered "busy" until the Studio was restarted.
- The automatic split (no AI model) only covered the start of long videos: it made ~45 s clips and dropped everything after the first `max_clips`. Clips are now sized to cover the whole video, and a warning says where the plan stops when the length limit makes full coverage impossible.
- A failed audio decode was cached as an empty waveform, leaving the waveform blank for that video for good.
- `step_shorts.__version__` said `0.1.0`; it now reads the installed package version.
- A range that starts after the end of the video failed with raw FFmpeg output. It now fails that clip with a readable message, and a range that runs slightly past the end is trimmed to it.
- A sign-in token containing non-ASCII characters produced a 500 instead of a 401.

### Added

- Cancelling a New Project job in the Studio stops the running FFmpeg processes straight away instead of waiting for them.
- Every FFmpeg/ffprobe process has a timeout (2 hours; `STEP_SHORTS_FFMPEG_TIMEOUT` in seconds, `0` for none), so a hung process can't hang a job for good.
- `encoder: "auto"` (tools, CLI, and what the Studio now uses): NVENC when a test encode works on this machine, else libx264. `check_setup` reports the result of that test encode.
- The number of clips rendered at once is chosen for the machine when `max_workers` isn't given.
- `step-shorts-cli init-brand` writes a starter `brand.json` from a template that ships in the package, so `uvx` installs need no clone.
- `step-shorts-cli rotate-token` replaces the Studio sign-in token.
- Links to the Studio carry a one-time sign-in code (single use, two minutes) instead of the long-lived token.
- `step-shorts-studio` writes `studio_launch_error.log` when it can't start (it has no console to show the error).
- ruff lint in CI; CI also runs on macOS and on Python 3.10 and 3.13.

### Changed

- **Unknown fields in steps and style are now errors** (`StepSpec`, `Callout`, `RenderStyle`), so a misspelled name such as `crop_x` is reported instead of ignored. A hand-edited `project.json` with extra keys inside `steps` or `style` has to drop them.
- The `render_step_shorts` MCP tool declares `steps` as a list of step objects, so clients receive the full field schema. `encoder` and `order` are enumerations: an unknown value is an error instead of silently falling back.
- MCP tool results are compact JSON, and `analyze_video` returns a short brand summary instead of the whole profile.
- `anthropic` and `keyring` moved to the optional `studio` extra. Without it the Studio still runs (OpenAI-compatible models and the automatic split; keys in a user-only file). The setup scripts install the extra.
- Secret files (`studio_auth.json`, `secrets.json`) are created user-only from the start rather than chmod-ed afterwards.
- `brand.example.json` moved into the package (`src/step_shorts/brand.example.json`).
- `brand.json` is looked for in the repo root only in a source checkout.
- Packaging: SPDX `license = "MIT"` with license files, project URLs, classifiers; needs setuptools 77+ to build.

## 0.4.0

Initial public release. `RENDERER_VERSION` 5.
