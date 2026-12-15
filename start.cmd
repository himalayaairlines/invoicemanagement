@echo off
rem Starts the REAL system (empty at first, no demo data) on http://localhost:8095.
cd /d "%~dp0"
echo [%date% %time%] Starting the system. > start-log.txt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\new-local-env.ps1 >> start-log.txt 2>&1
if not exist .env (echo Could not create .env >> start-log.txt & echo Could not create the settings file .env. See start-log.txt & pause & exit /b 1)
set /a tries=0
:wait
docker info >nul 2>&1
if not errorlevel 1 goto up
set /a tries+=1
if %tries% geq 60 (echo DOCKER_NOT_READY >> start-log.txt & echo Docker is not running. Start Docker Desktop and run start.cmd again. & pause & exit /b 1)
timeout /t 5 /nobreak >nul
goto wait
:up
rem The earlier version of this project ran under the name afin-dev; stop it so the port is free.
docker compose -p afin-dev down >> start-log.txt 2>&1
echo Building and starting. The first start takes several minutes. Progress: start-log.txt
docker compose up -d --build --wait >> start-log.txt 2>&1
set code=%errorlevel%
docker compose ps >> start-log.txt 2>&1
echo EXIT_CODE=%code% >> start-log.txt
if not "%code%"=="0" (echo Start failed. See start-log.txt & pause & exit /b 1)
echo Started: http://localhost:8095
if exist setup-code.txt (echo First time? Your setup code is in setup-code.txt & start "" notepad setup-code.txt)
start "" http://localhost:8095
