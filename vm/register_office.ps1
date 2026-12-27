# (Re)register the office VM's Ground Control in Claude Code (user scope, ~/.claude.json; never in git).
# Run after the laptop restarts: Hyper-V's Default Switch gives the VM a new IP each boot.
$ErrorActionPreference = 'Stop'
$token = (Get-Content (Join-Path $PSScriptRoot 'share\token.txt') -Raw).Trim()
if ((Get-VM gc-office).State -ne 'Running') { Start-VM gc-office; Start-Sleep 60 }
$ip = $null
for ($i = 0; $i -lt 30 -and -not $ip; $i++) {
    $ip = (Get-VMNetworkAdapter gc-office).IPAddresses | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' } | Select-Object -First 1
    if (-not $ip) { Start-Sleep 5 }
}
if (-not $ip) { throw 'The VM has no IPv4 address yet; try again in a minute.' }
if ((claude mcp list 2>$null) -match 'ground-control-office') { claude mcp remove ground-control-office --scope user | Out-Null }
claude mcp add --transport http --scope user ground-control-office "http://${ip}:8765/mcp/$token" | Out-Null
"ground-control-office registered at http://${ip}:8765/mcp/<secret>"
