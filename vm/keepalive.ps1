# Office VM: restart Ground Control when its port stops listening, or when it listens but no longer answers.
# Run every 2 minutes by the 'GC keepalive' task through keepalive.vbs (hidden, so nothing flashes into screen
# recordings). 12-25 and 12-26 the server was found dead after runs with the watchdog not restarting it; 12-28 it
# was frozen with its port still open, and nothing restarted it.
$log = 'C:\gc\share\keepalive.log'
function Test-Answer {   # any HTTP answer will do, also 404: a frozen server gives none
    try { $r = [Net.WebRequest]::Create('http://127.0.0.1:8765/alive'); $r.Timeout = 10000; $r.GetResponse().Close(); $true }
    catch [Net.WebException] { $null -ne $_.Exception.Response }
}
$conn = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($conn) {
    foreach ($i in 1..6) { if (Test-Answer) { exit }; Start-Sleep 5 }   # about 90 s without one answer: frozen
    $why = "port 8765 open but no answer (pid $($conn.OwningProcess))"
} else { $why = 'port 8765 closed' }
Add-Content $log "$(Get-Date -Format s) $why`: restarting Ground Control"
# A server stuck inside Windows cannot be killed (12-28): then only a restart of this VM helps. At most one an hour.
if ($conn -and (Select-String -Path $log -Pattern "pid $($conn.OwningProcess)\)" -SimpleMatch:$false -ErrorAction SilentlyContinue | Measure-Object).Count -ge 2) {
    $up = (Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    if ($up.TotalMinutes -gt 60) { Add-Content $log "$(Get-Date -Format s) it cannot be killed: restarting the VM"; shutdown /r /t 5 /f; exit }
}
schtasks /end /tn "Ground Control" | Out-Null
if ($conn) { Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue }
Start-Sleep 2
schtasks /run /tn "Ground Control" | Out-Null
