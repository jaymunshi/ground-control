# Run once inside the VM as admin: point the 'Ground Control' logon task at gc_hidden.ps1 and restart it.
$ErrorActionPreference = 'Stop'
# conhost --headless: no console window at all (Task Scheduler ignores -WindowStyle Hidden at logon)
$act = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument '--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\gc\plugin\vm\gc_hidden.ps1'
Set-ScheduledTask -TaskName 'Ground Control' -Action $act | Out-Null
Stop-ScheduledTask -TaskName 'Ground Control' -ErrorAction SilentlyContinue
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*gc_hidden.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Get-Process cmd -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like '*cmd.exe*' } | Stop-Process -Force
Start-Sleep 2
Start-ScheduledTask -TaskName 'Ground Control'
