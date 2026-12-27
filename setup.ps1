# One-step Windows setup for step-shorts-mcp (Claude Desktop + Claude Code)
# If Windows refuses to run it ("running scripts is disabled on this system"), start it with:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "`n=== step-shorts-mcp Setup (Windows) ===`n" -ForegroundColor Cyan

# 1. Check Python (3.10+)
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: Python 3.10+ is not installed or not on PATH." -ForegroundColor Red
    Write-Host "Install it with: winget install Python.Python.3.12" -ForegroundColor Yellow
    exit 1
}
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Python 3.10+ is required (found $(python --version))." -ForegroundColor Red
    Write-Host "Install it with: winget install Python.Python.3.12" -ForegroundColor Yellow
    exit 1
}
$pyVer = python --version
Write-Host "[OK] Found $pyVer" -ForegroundColor Green

# 2. Check FFmpeg
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "ERROR: FFmpeg was not found on PATH." -ForegroundColor Red
    Write-Host "Install it with: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    Write-Host "Then restart your terminal and re-run .\setup.ps1" -ForegroundColor Yellow
    exit 1
}
Write-Host "[OK] Found FFmpeg" -ForegroundColor Green

# 3. Create venv & install package (+ CUDA runtime for GPU transcription if an NVIDIA GPU is present)
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvDir)) {
    Write-Host "`nCreating virtual environment..."
    python -m venv $VenvDir
}
$Extras = "[studio]"
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $Extras = "[studio,gpu]"
    Write-Host "[OK] NVIDIA GPU detected - installing CUDA runtime for fast GPU transcription (~1 GB, first run only)" -ForegroundColor Green
}
Write-Host "Installing dependencies (this may take a few minutes on first run)..."
& $VenvPython -m pip install -e "$RepoRoot$Extras"
if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: pip install failed." -ForegroundColor Red; exit 1 }

# 4. Create brand.json from template if missing
$BrandFile = Join-Path $RepoRoot "brand.json"
if (-not (Test-Path $BrandFile)) {
    & (Join-Path $VenvDir "Scripts\step-shorts-cli.exe") init-brand --path $BrandFile | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: could not create brand.json." -ForegroundColor Red; exit 1 }
    Write-Host "[OK] Created brand.json from the bundled template (edit it with your business name & glossary)" -ForegroundColor Green
}

# 5. Register MCP server in Claude Desktop config (classic installer + Microsoft Store/MSIX build).
#    Done in Python: writes UTF-8 without BOM and avoids PowerShell 5.1 JSON/argument-quoting quirks.
$McpExe = Join-Path $VenvDir "Scripts\step-shorts-mcp.exe"
& $VenvPython (Join-Path $RepoRoot "scripts\register_claude_desktop.py") $McpExe $BrandFile
if ($LASTEXITCODE -ne 0) { Write-Host "WARNING: could not register in Claude Desktop config" -ForegroundColor Yellow }

# 6. Desktop + Start-menu shortcut for Step Shorts Studio
& (Join-Path $VenvDir "Scripts\step-shorts-cli.exe") shortcut
if ($LASTEXITCODE -eq 0) { Write-Host "[OK] Added 'Step Shorts Studio' to the desktop and Start menu" -ForegroundColor Green }

Write-Host "`n=== All Done! ===" -ForegroundColor Cyan
Write-Host "1. Edit $BrandFile with your business name, colors, logo, and glossary terms."
Write-Host "2. Fully quit and reopen Claude Desktop."
Write-Host "3. Select the 'edit_tutorial_into_shorts' prompt from the MCP menu and paste your video path."
Write-Host "   ...or double-click 'Step Shorts Studio' on the desktop to make clips without Claude Desktop."
Write-Host "`n(Optional) For Claude Code CLI, run:"
Write-Host "  claude mcp add step-shorts -e STEP_SHORTS_BRAND=`"$BrandFile`" -- `"$McpExe`"`n" -ForegroundColor Gray
