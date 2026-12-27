"""Register the step-shorts MCP server in Claude Desktop config file(s).

Usage: python scripts/register_claude_desktop.py <mcp_executable> <brand_json_path> [config_dir ...]

With no config dirs, every known Claude Desktop location for this OS is updated:
- Windows classic installer:  %APPDATA%\\Claude
- Windows Store / MSIX build: %LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude
- macOS:                      ~/Library/Application Support/Claude
- Linux:                      ~/.config/Claude

Writes UTF-8 *without* a BOM (Windows PowerShell 5.1's Set-Content adds one, which breaks JSON parsing),
keeps every other server entry, and leaves a .bak copy of any existing config.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def default_config_dirs() -> list[Path]:
    if os.name == "nt":
        dirs = [Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming")) / "Claude"]
        packages = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Packages"
        if packages.is_dir():
            dirs += [p / "LocalCache" / "Roaming" / "Claude" for p in packages.glob("Claude_*") if p.is_dir()]
        return dirs
    if sys.platform == "darwin":
        return [Path.home() / "Library" / "Application Support" / "Claude"]
    return [Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude"]


def register(config_dir: Path, mcp_exe: str, brand_json: str) -> Path:
    cfg = config_dir / "claude_desktop_config.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    data: dict = {}
    if cfg.exists():
        shutil.copy2(cfg, cfg.with_name(cfg.name + ".bak"))
        text = cfg.read_text(encoding="utf-8-sig").strip()
        data = json.loads(text) if text else {}
    data.setdefault("mcpServers", {})["step-shorts"] = {
        "command": mcp_exe,
        "env": {"STEP_SHORTS_BRAND": brand_json},
    }
    cfg.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return cfg


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    mcp_exe, brand_json = sys.argv[1], sys.argv[2]
    dirs = [Path(d) for d in sys.argv[3:]] or default_config_dirs()
    for d in dirs:
        try:
            print(f"[OK] Registered 'step-shorts' in Claude Desktop: {register(d, mcp_exe, brand_json)}")
        except (OSError, ValueError) as exc:
            print(f"WARNING: could not update {d}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
