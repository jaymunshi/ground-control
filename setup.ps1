# Ground Control setup: venv + requirements + LOCAL_SCREEN_PYTHON, a Start-menu shortcut, then the control panel.
# Run from this folder:  powershell -ExecutionPolicy Bypass -File setup.ps1
# Every setting (work screen, safety, models, voice) lives in the control panel, saved to
# %APPDATA%\ground-control\settings.json and read live by the server. -Monitor still works for scripts.
param([string]$Monitor = '', [switch]$NoPanel)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venv = Join-Path $root '.venv'
$noPython = 'Python 3.11 or newer was not found. Install it (winget install Python.Python.3.12), open a NEW terminal and run setup again.'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw $noPython }
# A clean Windows has a "python" that only points to the Microsoft Store: it prints no version.
$ErrorActionPreference = 'Continue'
$ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
$ErrorActionPreference = 'Stop'
if (-not $ver) { throw $noPython }
if ([version]$ver -lt [version]'3.11') { throw "Python $ver found; 3.11 or newer is needed." }
if (-not (Test-Path $venv)) { & python -m venv $venv }
$py = Join-Path $venv 'Scripts\python.exe'
$pyw = Join-Path $venv 'Scripts\pythonw.exe'
& $py -m pip install --upgrade pip -q
& $py -m pip install -q -r (Join-Path $root 'server\requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Installing the Python packages failed (see above). Check the internet connection and run setup again.' }

function Test-Packages {
  $ErrorActionPreference = 'Continue'
  & $py -c "import mcp, mss, PIL, pyautogui, pywinauto, requests, tkinter, win32ui" 2>$null
  $LASTEXITCODE -eq 0
}
if (-not (Test-Packages)) {
  # pywin32 needs mfc140u.dll from the Microsoft Visual C++ runtime, which a clean Windows does not have.
  if (-not (Test-Path (Join-Path $env:SystemRoot 'System32\mfc140u.dll')) -and (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host 'Installing the Microsoft Visual C++ runtime (Windows may ask for permission)...'
    & winget install --id Microsoft.VCRedist.2015+.x64 -e --silent --accept-source-agreements --accept-package-agreements --disable-interactivity | Out-Null
  }
  if (-not (Test-Packages)) {
    & $py -c "import mcp, mss, PIL, pyautogui, pywinauto, requests, tkinter, win32ui"
    throw 'The Python packages do not load (see above). Install the Microsoft Visual C++ runtime from https://aka.ms/vs/17/release/vc_redist.x64.exe and run setup again.'
  }
}
Write-Host 'packages ok'
[Environment]::SetEnvironmentVariable('LOCAL_SCREEN_PYTHON', $py, 'User')
Write-Host "LOCAL_SCREEN_PYTHON = $py"

# Move old per-setting environment variables into the settings file (they would override the panel).
$server = Join-Path $root 'server'
$names = 'MONITOR','TAKEOVER','CONFIRM','DRY_RUN','HUD','COOLDOWN','URL_TYPE_S','URL','IDLE_S'
$moved = @{}
foreach ($n in $names) {
  $v = [Environment]::GetEnvironmentVariable("LOCAL_SCREEN_$n", 'User')
  if ($v) { $moved[$n.ToLower()] = $v; [Environment]::SetEnvironmentVariable("LOCAL_SCREEN_$n", $null, 'User') }
}
if ($Monitor) { $moved['monitor'] = $Monitor }
if ($moved.Count) {
  $json = ($moved | ConvertTo-Json -Compress)
  & $py -c "import json, sys; sys.path.insert(0, sys.argv[1]); import gcconfig; s = gcconfig.load(); s.update(json.loads(sys.argv[2])); print('settings:', gcconfig.save(s))" $server $json
}

# Start-menu shortcut to the control panel (no console window).
$lnk = Join-Path ([Environment]::GetFolderPath('Programs')) 'Ground Control panel.lnk'
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + (Join-Path $server 'panel.py') + '"'
$s.WorkingDirectory = $server
$s.Description = 'Ground Control settings'
$s.Save()
$v = $sh.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Programs')) 'Ground Control voice.lnk'))
$v.TargetPath = $pyw
$v.Arguments = '"' + (Join-Path $server 'voice.py') + '"'
$v.WorkingDirectory = $server
$v.Description = 'Ground Control push-to-talk'
$v.Save()
Write-Host "Start menu: Ground Control panel, Ground Control voice"
$wd = Join-Path $env:LOCALAPPDATA 'ground-control\whisper'
if (Test-Path (Join-Path $wd 'ggml-base.en.bin')) { Write-Host "Voice: whisper.cpp ready in $wd" }
else { Write-Host "Voice: whisper.cpp not installed (optional; see README, Voice)" }

try { Invoke-RestMethod -TimeoutSec 3 http://127.0.0.1:8090/health | Out-Null; Write-Host 'Vision server: reachable on port 8090' }
catch { Write-Host 'Vision server: not running on port 8090 (needed for screen_find and describe; see README)' }
if (-not $NoPanel) { Start-Process -FilePath $pyw -ArgumentList ('"' + (Join-Path $server 'panel.py') + '"') -WorkingDirectory $server }
Write-Host 'Done. Restart Claude Code once; panel changes apply live after that.'
