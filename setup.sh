#!/usr/bin/env bash
# One-step macOS / Linux setup for step-shorts-mcp (Claude Desktop + Claude Code)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

echo ""
echo "=== step-shorts-mcp Setup (macOS / Linux) ==="
echo ""

# 1. Check Python
if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 (3.10+) is not installed."
  echo "macOS: brew install python"
  exit 1
fi
if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "ERROR: Python 3.10+ is required (found $(python3 --version))."
  exit 1
fi
echo "[OK] Found $(python3 --version)"

# 2. Check FFmpeg
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ERROR: ffmpeg is not installed. Install it, then run ./setup.sh again."
  echo "macOS: brew install ffmpeg"
  echo "Ubuntu/Debian: sudo apt install ffmpeg"
  exit 1
fi
echo "[OK] Found FFmpeg"

# 3. Create venv & install package
VENV_DIR="$REPO_ROOT/.venv"
if [ ! -d "$VENV_DIR" ]; then
  echo "Creating virtual environment..."
  python3 -m venv "$VENV_DIR"
fi
EXTRAS="[studio]"
if command -v nvidia-smi >/dev/null 2>&1; then
  EXTRAS="[studio,gpu]"
  echo "[OK] NVIDIA GPU detected - installing CUDA runtime for fast GPU transcription"
fi
echo "Installing dependencies (this may take a few minutes on first run)..."
"$VENV_DIR/bin/python" -m pip install -e "$REPO_ROOT$EXTRAS"

# 4. Create brand.json if missing
if [ ! -f "$REPO_ROOT/brand.json" ]; then
  "$VENV_DIR/bin/step-shorts-cli" init-brand --path "$REPO_ROOT/brand.json" >/dev/null
  echo "[OK] Created brand.json (edit it with your business name & glossary)"
fi

# 5. Register in Claude Desktop config (macOS / Linux)
MCP_BIN="$VENV_DIR/bin/step-shorts-mcp"
"$VENV_DIR/bin/python" "$REPO_ROOT/scripts/register_claude_desktop.py" "$MCP_BIN" "$REPO_ROOT/brand.json"

# 6. Desktop / app-menu launcher for Step Shorts Studio
"$VENV_DIR/bin/step-shorts-cli" shortcut && echo "[OK] Added a 'Step Shorts Studio' launcher"

echo ""
echo "=== All Done! ==="
echo "1. Edit $REPO_ROOT/brand.json with your business name, colors, logo, and glossary terms."
echo "2. Fully quit and reopen Claude Desktop."
echo "3. Pick the 'edit_tutorial_into_shorts' prompt from the MCP menu and paste your video path."
echo ""
echo "(Optional) For Claude Code CLI, run:"
echo "  claude mcp add step-shorts -e STEP_SHORTS_BRAND=\"$REPO_ROOT/brand.json\" -- \"$MCP_BIN\""
echo ""
