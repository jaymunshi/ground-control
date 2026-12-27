# Office VM: restart Ground Control when its port stops listening. Run every 2 minutes by the
# 'GC keepalive' task through keepalive.vbs (hidden, so nothing flashes into screen recordings).
# 12-25 and 12-26 the server was found dead after runs with the watchdog not restarting it.
if (-not (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)) {
    Add-Content C:\gc\share\keepalive.log "$(Get-Date -Format s) port 8765 closed: restarting Ground Control"
    schtasks /end /tn "Ground Control" | Out-Null
    Start-Sleep 2
    schtasks /run /tn "Ground Control" | Out-Null
}
