# Runs ONCE inside the office VM, in an admin PowerShell, after the host copied C:\gc\gc-vm.zip and C:\gc\token.txt in.
# Same layout as the sandbox (C:\gc\python, venv, plugin, share), so sandbox\start.cmd and start.py work unchanged.
$ErrorActionPreference = 'Stop'
$gc = 'C:\gc'
if (-not (Test-Path "$gc\gc-vm.zip")) { throw "$gc\gc-vm.zip missing: copy it in from the host first." }

Expand-Archive -Path "$gc\gc-vm.zip" -DestinationPath $gc -Force
New-Item -ItemType Directory -Force "$gc\share" | Out-Null
Move-Item -Force "$gc\token.txt" "$gc\share\token.txt"

# Port for Ground Control's locked HTTP connection (host only reaches it over Hyper-V's private switch).
if (-not (Get-NetFirewallRule -DisplayName 'Ground Control MCP' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'Ground Control MCP' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 | Out-Null
}

# Start Ground Control when 'agent' signs in (needs the interactive desktop, so a logon task, not a service).
$act = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c C:\gc\plugin\sandbox\start.cmd'
$trg = New-ScheduledTaskTrigger -AtLogOn -User "$env:COMPUTERNAME\agent"
$prn = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\agent" -LogonType Interactive -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Ground Control' -Action $act -Trigger $trg -Principal $prn -Settings $set -Force | Out-Null

# Sign in automatically (blank password; the VM is on the private NAT switch) and never lock, sleep or blank the screen.
$wl = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Set-ItemProperty $wl AutoAdminLogon '1'
Set-ItemProperty $wl DefaultUserName 'agent'
Set-ItemProperty $wl DefaultPassword ''
New-Item -Force 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Personalization' | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Personalization' NoLockScreen 1 -Type DWord
powercfg /change standby-timeout-ac 0
powercfg /change monitor-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
Set-ItemProperty 'HKCU:\Control Panel\Desktop' ScreenSaveActive '0'

Remove-Item "$gc\gc-vm.zip"
Start-ScheduledTask -TaskName 'Ground Control'
Start-Sleep 15
Get-Content "$gc\share\server.log" -Tail 5
"SETUP DONE"
