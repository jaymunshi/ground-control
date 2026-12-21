# One-step setup for local-screen: venv + requirements + LOCAL_SCREEN_PYTHON.
# Run from this folder:  powershell -ExecutionPolicy Bypass -File setup.ps1 [-Monitor 2]
param([int]$Monitor = 0)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venv = Join-Path $root '.venv'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Python 3.11+ is not on PATH. Install it from python.org first.' }
$ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$ver -lt [version]'3.11') { throw "Python $ver found; 3.11 or newer is needed." }
if (-not (Test-Path $venv)) { & python -m venv $venv }
$py = Join-Path $venv 'Scripts\python.exe'
& $py -m pip install --upgrade pip -q
& $py -m pip install -q -r (Join-Path $root 'server\requirements.txt')
& $py -c "import mcp, mss, PIL, pyautogui, pywinauto, requests; print('packages ok')"
[Environment]::SetEnvironmentVariable('LOCAL_SCREEN_PYTHON', $py, 'User')
if ($Monitor -gt 0) { [Environment]::SetEnvironmentVariable('LOCAL_SCREEN_MONITOR', "$Monitor", 'User') }
Write-Host "LOCAL_SCREEN_PYTHON = $py"
if ($Monitor -gt 0) { Write-Host "LOCAL_SCREEN_MONITOR = $Monitor" }
try { Invoke-RestMethod -TimeoutSec 3 http://127.0.0.1:8090/health | Out-Null; Write-Host 'Vision server: reachable on port 8090' }
catch { Write-Host 'Vision server: not running on port 8090 (needed for screen_find and describe; see README)' }
Write-Host 'Done. Restart Claude Code so it picks up the new variables.'
