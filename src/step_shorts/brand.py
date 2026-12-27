"""Reusable brand profile (brand.json) for business branding, logo, and Whisper glossary."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class BrandProfile(BaseModel):
    brand_name: str = Field(default="", description="Business/brand name shown at the top of Shorts")
    logo_path: str | None = Field(
        default=None,
        description="Optional path to a transparent PNG logo shown above the step badge (replaces brand_name text)",
    )
    videos_dir: str | None = Field(
        default=None,
        description="Optional default folder where raw tutorial videos live (used by list_videos so you never copy-paste paths)",
    )
    speech_isolator_path: str | None = Field(
        default=None,
        description="Optional path to local crunchygeoduck/speech-isolator repo folder (runs MossFormer2/DeepFilterNet3 factory speech isolation)",
    )
    speech_isolator_strength: int = Field(
        default=50,
        ge=0,
        le=100,
        description="Default speech-isolator strength (0=bypass, 50=Reference, 100=max)",
    )
    auto_clean_speech: bool = Field(
        default=False,
        description="If true, analyze_video automatically runs factory speech isolation before transcription & rendering",
    )
    bg_color: str = Field(default="#0F172A", description="Canvas background hex for branded_letterbox")
    accent_color: str = Field(default="#F59E0B", description="Badge & active-word caption highlight hex")
    initial_prompt: str = Field(
        default="",
        description="Permanent domain glossary passed to Whisper (company name, product models, trade terms)",
    )
    caption_fixes: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Permanent Whisper typo-correction dictionary applied before burning captions. "
            "Prefer multi-word phrases; a single common word (e.g. 'screen') is replaced in EVERY video."
        ),
    )
    aspect: Literal["9:16", "4:5", "1:1", "16:9"] = Field(
        default="9:16",
        description="Default output shape: 9:16 (Shorts/Reels/TikTok), 4:5 or 1:1 (feed), 16:9 (condensed/web edits)",
    )
    show_step_total: bool = Field(default=False, description="Badges read 'STEP 3 OF 11'")
    end_card_text: str = Field(default="", description="Closing message on every clip, e.g. 'Full build on our channel'")
    tighten_pauses_sec: float = Field(
        default=0.0, ge=0.0, le=10.0, description="Cut silent pauses this long or longer (0 = off; 1.2 is good for raw footage)"
    )
    default_hashtags: list[str] = Field(default_factory=list, description="Hashtags added to every clip in the upload kit")
    duration_limits: dict[str, float] | None = Field(
        default=None,
        description="Platform length limits in seconds (warn when a clip is longer). Default: YouTube Shorts 180, Instagram Reels 180, TikTok 600",
    )
    target_platforms: list[str] = Field(
        default_factory=list,
        description="Platforms whose length limit is enforced, e.g. ['YouTube Shorts', 'TikTok'] or ['Custom']",
    )
    custom_max_sec: float | None = Field(default=None, description="Max clip length for 'Custom' (null = no limit)")
    loaded_from: str | None = Field(default=None, description="Path of the brand.json this profile was loaded from")


BRAND_ENV_VAR = "STEP_SHORTS_BRAND"


def user_config_dir() -> Path:
    """Per-user config folder (%APPDATA%\\step-shorts on Windows, ~/.config/step-shorts elsewhere)."""
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "step-shorts"
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "step-shorts"


def brand_search_paths() -> list[Path]:
    """Ordered brand.json candidates.

    1. `STEP_SHORTS_BRAND` env var (set it in the MCP config `env` block — works for `uvx` installs)
    2. Repo root next to pyproject.toml (local clone / `pip install -e .`)
    3. Per-user config folder (see `user_config_dir`)
    4. Current working directory
    """
    candidates: list[Path] = []
    env_path = os.environ.get(BRAND_ENV_VAR, "").strip()
    if env_path:
        candidates.append(Path(env_path).expanduser())
    repo_root = Path(__file__).resolve().parents[2]
    if (repo_root / "pyproject.toml").is_file():  # only a source checkout has one (not site-packages/..)
        candidates.append(repo_root / "brand.json")
    candidates.append(user_config_dir() / "brand.json")
    candidates.append(Path.cwd() / "brand.json")
    return candidates


BRAND_TEMPLATE = Path(__file__).resolve().parent / "brand.example.json"


def init_brand(path: str | Path | None = None, force: bool = False) -> Path:
    """Write a starter brand.json (from the bundled template) and return its path.

    Default location: `STEP_SHORTS_BRAND` if set, else the per-user config folder — both are searched
    automatically, so a `uvx` install needs no clone to get a template.
    """
    env_path = os.environ.get(BRAND_ENV_VAR, "").strip()
    dest = Path(path).expanduser() if path else (Path(env_path).expanduser() if env_path else user_config_dir() / "brand.json")
    if dest.is_dir():
        dest = dest / "brand.json"
    if dest.exists() and not force:
        raise FileExistsError(f"{dest} already exists (use --force to overwrite it).")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(BRAND_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    return dest


def default_brand_path() -> Path:
    """First existing brand.json from `brand_search_paths()` (or the env/user-config path if none exist)."""
    candidates = brand_search_paths()
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    env_path = os.environ.get(BRAND_ENV_VAR, "").strip()
    return Path(env_path).expanduser() if env_path else user_config_dir() / "brand.json"


def load_brand_profile(brand_json_path: str | Path | None = None) -> BrandProfile:
    """Load BrandProfile from an explicit path or auto-discovered brand.json; returns defaults if absent."""
    path = Path(brand_json_path).expanduser().resolve() if brand_json_path else default_brand_path()
    if not path.exists():
        if brand_json_path:
            raise FileNotFoundError(f"brand.json not found: {path}")
        return BrandProfile()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    data.pop("loaded_from", None)
    profile = BrandProfile(**data)
    profile.loaded_from = str(path)
    if profile.logo_path:
        lp = Path(profile.logo_path)
        if not lp.is_absolute():
            lp = (path.parent / lp).resolve()
        profile.logo_path = str(lp) if lp.exists() else None
    return profile
