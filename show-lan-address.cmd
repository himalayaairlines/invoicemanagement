@echo off
rem Shows the address other devices on the same Wi-Fi/LAN use to open the system.
cd /d "%~dp0"
powershell -NoProfile -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notmatch 'vEthernet|WSL|Docker|Loopback' } | ForEach-Object { '{0,-30} http://{1}:8085' -f $_.InterfaceAlias, $_.IPAddress }" > lan-address.txt
type lan-address.txt
echo.
echo Open the address above on a phone or laptop connected to the same Wi-Fi.
timeout /t 15
