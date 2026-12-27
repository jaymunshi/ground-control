# Logon task target inside the office VM: run Ground Control hidden, with the workbench tools, and restart it
# whenever it exits (watchdog). Stop the 'Ground Control' scheduled task to stop the loop.
$env:LOCAL_SCREEN_WORKBENCH = '1'
while ($true) {
    Start-Process cmd.exe -ArgumentList '/c C:\gc\plugin\sandbox\start.cmd' -WindowStyle Hidden -Wait
    Start-Sleep 5
}
