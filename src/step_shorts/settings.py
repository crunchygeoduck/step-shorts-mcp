"""Per-user Studio settings: AI model provider, API keys (OS keychain), studio token and recent projects.

Everything lives in the per-user config folder (%APPDATA%\\step-shorts or ~/.config/step-shorts; override
with STEP_SHORTS_CONFIG_DIR). API keys are stored in the OS keychain (Windows Credential Manager, macOS
Keychain, Secret Service) and are never sent back to the browser.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .brand import user_config_dir

ProviderKind = Literal["none", "anthropic", "openai_compatible"]
KEYRING_SERVICE = "step-shorts"

# Ready-made presets for the Studio's model picker. Any OpenAI-compatible server works via "custom".
PROVIDER_PRESETS: dict[str, dict[str, Any]] = {
    "none": {"label": "No AI model — automatic split", "kind": "none", "base_url": "", "model": "", "key_env": None},
    "anthropic": {
        "label": "Anthropic Claude (API key or `ant auth login`)", "kind": "anthropic", "base_url": "",
        "model": "claude-opus-5-5", "key_env": "ANTHROPIC_API_KEY",
    },
    "openai": {
        "label": "OpenAI", "kind": "openai_compatible", "base_url": "https://api.openai.com/v1",
        "model": "", "key_env": "OPENAI_API_KEY",
    },
    "openrouter": {
        "label": "OpenRouter (hundreds of models)", "kind": "openai_compatible",
        "base_url": "https://openrouter.ai/api/v1", "model": "", "key_env": "OPENROUTER_API_KEY",
    },
    "gemini": {
        "label": "Google Gemini", "kind": "openai_compatible",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "", "key_env": "GEMINI_API_KEY",
    },
    "groq": {
        "label": "Groq", "kind": "openai_compatible", "base_url": "https://api.groq.com/openai/v1",
        "model": "", "key_env": "GROQ_API_KEY",
    },
    "ollama": {
        "label": "Ollama (local, no key)", "kind": "openai_compatible", "base_url": "http://localhost:11434/v1",
        "model": "", "key_env": None,
    },
    "lmstudio": {
        "label": "LM Studio (local, no key)", "kind": "openai_compatible", "base_url": "http://localhost:1234/v1",
        "model": "", "key_env": None,
    },
    "custom": {
        "label": "Other OpenAI-compatible server", "kind": "openai_compatible", "base_url": "",
        "model": "", "key_env": None,
    },
}

_lock = threading.Lock()


def config_dir() -> Path:
    override = os.environ.get("STEP_SHORTS_CONFIG_DIR")
    path = Path(override).expanduser() if override else user_config_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(name: str, default: Any) -> Any:
    p = config_dir() / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, data: Any, private: bool = False) -> None:
    """Atomic JSON write. `private` files (tokens, keys) are created user-only (0600) from the start,
    never world-readable for a moment and chmod-ed afterwards."""
    p = config_dir() / name
    tmp = p.with_suffix(p.suffix + ".partial")
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if private:
        tmp.unlink(missing_ok=True)  # a leftover file would keep its old, wider permissions
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------- model settings


class ModelSettings(BaseModel):
    preset: str = Field(default="none", description="Key of PROVIDER_PRESETS")
    model: str = Field(default="", description="Model id, e.g. claude-opus-5-5, gpt-5, llama3.3, google/gemini-2.5-pro")
    base_url: str = Field(default="", description="OpenAI-compatible base URL (ignored for Anthropic)")
    effort: Literal["low", "medium", "high"] = Field(default="medium", description="Claude effort (Anthropic only)")
    timeout_sec: float = Field(default=600.0, ge=10.0, le=3600.0)

    @property
    def kind(self) -> ProviderKind:
        return PROVIDER_PRESETS.get(self.preset, PROVIDER_PRESETS["custom"])["kind"]

    def resolved_base_url(self) -> str:
        return (self.base_url or PROVIDER_PRESETS.get(self.preset, {}).get("base_url") or "").rstrip("/")

    def resolved_model(self) -> str:
        return self.model or PROVIDER_PRESETS.get(self.preset, {}).get("model") or ""


def load_model_settings() -> ModelSettings:
    data = _read("models.json", {})
    try:
        settings = ModelSettings(**data)
    except Exception:
        settings = ModelSettings()
    if settings.preset not in PROVIDER_PRESETS:
        settings.preset = "custom"
    return settings


def save_model_settings(settings: ModelSettings) -> None:
    if settings.preset not in PROVIDER_PRESETS:
        raise ValueError(f"Unknown provider '{settings.preset}'")
    with _lock:
        _write("models.json", settings.model_dump())


# ---------------------------------------------------------------- API keys


def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring

        if isinstance(keyring.get_keyring(), FailKeyring):
            return None
        return keyring
    except Exception:
        return None


def set_api_key(preset: str, key: str | None) -> str:
    """Store (or with key=None/'' delete) the API key for a provider. Returns where it was stored."""
    kr = _keyring()
    key = (key or "").strip()
    with _lock:
        secrets_file = _read("secrets.json", {})
        if kr is not None:
            try:
                if key:
                    kr.set_password(KEYRING_SERVICE, preset, key)
                else:
                    try:
                        kr.delete_password(KEYRING_SERVICE, preset)
                    except Exception:
                        pass
                if secrets_file.pop(preset, None) is not None:
                    _write("secrets.json", secrets_file, private=True)
                return "keychain" if key else "removed"
            except Exception:
                pass  # fall through to the file store
        # No usable OS keychain (e.g. headless Linux): a user-only file in the config folder.
        if key:
            secrets_file[preset] = key
        else:
            secrets_file.pop(preset, None)
        _write("secrets.json", secrets_file, private=True)
        return "file" if key else "removed"


def get_api_key(preset: str) -> tuple[str | None, str]:
    """(key, source) where source is 'keychain' | 'file' | 'env:NAME' | 'none'."""
    kr = _keyring()
    if kr is not None:
        try:
            val = kr.get_password(KEYRING_SERVICE, preset)
            if val:
                return val, "keychain"
        except Exception:
            pass
    val = _read("secrets.json", {}).get(preset)
    if val:
        return val, "file"
    env = PROVIDER_PRESETS.get(preset, {}).get("key_env")
    if env and os.environ.get(env):
        return os.environ[env], f"env:{env}"
    return None, "none"


def key_status(preset: str) -> dict[str, Any]:
    """What the browser may know about a key: where it comes from and its last 4 characters."""
    key, source = get_api_key(preset)
    return {"has_key": bool(key), "source": source, "hint": f"…{key[-4:]}" if key and len(key) > 8 else ""}


# ---------------------------------------------------------------- studio token + port


def studio_token() -> str:
    """Persistent per-user Studio token (kept across restarts so an installed Studio app stays signed in)."""
    with _lock:
        data = _read("studio_auth.json", {})
        tok = data.get("token")
        if not tok:
            tok = secrets.token_urlsafe(24)
            _write("studio_auth.json", {"token": tok}, private=True)
        return tok


def rotate_studio_token() -> str:
    """Replace the Studio token. Every browser and installed Studio app has to sign in again, and a
    running Studio keeps the old token until it is restarted (the CLI command stops it first)."""
    with _lock:
        tok = secrets.token_urlsafe(24)
        _write("studio_auth.json", {"token": tok}, private=True)
        return tok


# ---------------------------------------------------------------- recent projects


def project_id(project_json_path: str | Path) -> str:
    import hashlib

    resolved = str(Path(project_json_path).expanduser().resolve()).lower() if os.name == "nt" else str(
        Path(project_json_path).expanduser().resolve()
    )
    return hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:12]


def recent_projects() -> dict[str, dict[str, Any]]:
    data = _read("projects.json", {})
    return data if isinstance(data, dict) else {}


def remember_project(project_json_path: str | Path, opened_at: float) -> str:
    path = Path(project_json_path).expanduser().resolve()
    pid = project_id(path)
    with _lock:
        data = recent_projects()
        entry = data.get(pid, {})
        entry.update({"path": str(path), "last_opened": opened_at})
        data[pid] = entry
        _write("projects.json", data)
    return pid


def forget_project(pid: str) -> bool:
    with _lock:
        data = recent_projects()
        removed = data.pop(pid, None) is not None
        _write("projects.json", data)
    return removed
