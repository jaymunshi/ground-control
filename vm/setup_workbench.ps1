# Run ONCE inside the office VM as admin, after the host copied C:\gc\pylib.zip and the updated plugin files in.
$ErrorActionPreference = 'Stop'
Expand-Archive -Path 'C:\gc\pylib.zip' -DestinationPath 'C:\gc\pylib' -Force
Remove-Item 'C:\gc\pylib.zip'
New-Item -ItemType Directory -Force 'C:\gc\work' | Out-Null

# LibreOffice for the agent: no welcome screen, no tips, recalculate xlsx/ods formulas on load. LO must be closed.
Get-Process soffice, soffice.bin -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep 2
$user = Join-Path $env:APPDATA 'LibreOffice\4\user'
New-Item -ItemType Directory -Force $user | Out-Null
$xcu = Join-Path $user 'registrymodifications.xcu'
$items = @'
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="ShowTipOfTheDay" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Setup/Product"><prop oor:name="ooSetupLastVersion" oor:op="fuse"><value>26.8</value></prop></item>
<item oor:path="/org.openoffice.Setup/Office"><prop oor:name="FirstStartWizardCompleted" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="OOXMLRecalcMode" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Formula/Load"><prop oor:name="ODFRecalcMode" oor:op="fuse"><value>0</value></prop></item>
'@
if (Test-Path $xcu) {
    $t = Get-Content $xcu -Raw
    $t = $t.Replace('</oor:items>', $items + '</oor:items>')
} else {
    $t = '<?xml version="1.0" encoding="UTF-8"?>' + "`n" + '<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">' + "`n" + $items + '</oor:items>'
}
Set-Content -Path $xcu -Value $t -Encoding UTF8

# Restart Ground Control through the (now looping, workbench-enabled) hidden launcher.
Stop-ScheduledTask -TaskName 'Ground Control' -ErrorAction SilentlyContinue
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -like '*gc_hidden.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep 2
Start-ScheduledTask -TaskName 'Ground Control'
'WORKBENCH SETUP DONE'
