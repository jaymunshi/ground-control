@echo off
rem Runs INSIDE Windows Sandbox at logon. Opens the MCP port in the box's own firewall, then starts Ground Control.
netsh advfirewall firewall show rule name="Ground Control MCP" > nul 2>&1 || netsh advfirewall firewall add rule name="Ground Control MCP" dir=in action=allow protocol=TCP localport=8765 > C:\gc\share\firewall.log 2>&1
C:\gc\python\python.exe C:\gc\plugin\sandbox\start.py > C:\gc\share\server.log 2>&1
