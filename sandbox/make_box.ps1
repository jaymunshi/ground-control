# Writes a fresh secret and ground-control.wsb, then starts Windows Sandbox (the "captive box").
# Needs the Windows Sandbox feature (Windows Features > Windows Sandbox, then reboot).
$ErrorActionPreference = 'Stop'
if (Get-Process WindowsSandboxRemoteSession, WindowsSandbox, WindowsSandboxClient -ErrorAction SilentlyContinue) {
    throw 'A sandbox is already open (Windows allows one). Close its window first.'
}
$here = $PSScriptRoot
$plugin = Split-Path $here -Parent
$venv = Join-Path (Split-Path $plugin -Parent) '.venv'
$cfg = Get-Content (Join-Path $venv 'pyvenv.cfg') | Where-Object { $_ -match '^home\s*=' }
$pyhome = ($cfg -split '=', 2)[1].Trim()
$share = Join-Path $here 'share'
$runtime = Join-Path $here 'runtime'          # Visual C++ runtime the clean box lacks (for pywin32's win32ui)
New-Item -ItemType Directory -Force $runtime | Out-Null
foreach ($dll in 'mfc140u.dll', 'msvcp140.dll') {
    if (-not (Test-Path (Join-Path $runtime $dll))) { Copy-Item (Join-Path $env:WINDIR "System32\$dll") $runtime }
}
New-Item -ItemType Directory -Force $share | Out-Null
foreach ($f in 'box.txt', 'server.log', 'firewall.log') { Remove-Item -ErrorAction SilentlyContinue (Join-Path $share $f) }
$bytes = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$token = ([BitConverter]::ToString($bytes) -replace '-', '').ToLower()
Set-Content -Encoding ascii (Join-Path $share 'token.txt') $token
$wsb = @"
<Configuration>
  <vGPU>Disable</vGPU>
  <Networking>Enable</Networking>
  <MemoryInMB>4096</MemoryInMB>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <PrinterRedirection>Disable</PrinterRedirection>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <ProtectedClient>Enable</ProtectedClient>
  <MappedFolders>
    <MappedFolder><HostFolder>$plugin</HostFolder><SandboxFolder>C:\gc\plugin</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$venv</HostFolder><SandboxFolder>C:\gc\venv</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$pyhome</HostFolder><SandboxFolder>C:\gc\python</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$share</HostFolder><SandboxFolder>C:\gc\share</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>cmd.exe /c C:\gc\plugin\sandbox\start.cmd</Command></LogonCommand>
</Configuration>
"@
$wsbPath = Join-Path $share 'ground-control.wsb'
Set-Content -Encoding utf8 $wsbPath $wsb
Write-Host "Starting the box. When it is up, its address is in $share\box.txt"
Start-Process $wsbPath
