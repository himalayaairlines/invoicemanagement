@echo off
rem Stops the real system. Your data stays; start.cmd brings it back.
cd /d "%~dp0"
docker compose stop
pause
