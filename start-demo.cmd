@echo off
rem Starts the DEMO system with invented sample data on http://localhost:8096. Separate from the real system.
cd /d "%~dp0"
echo [%date% %time%] Starting the demo. > start-demo-log.txt
docker info >nul 2>&1
if errorlevel 1 (echo Docker is not running. Start Docker Desktop first. & pause & exit /b 1)
echo Building and starting the demo. Progress: start-demo-log.txt
docker compose -f docker-compose.demo.yml up -d --build --wait >> start-demo-log.txt 2>&1
set code=%errorlevel%
echo EXIT_CODE=%code% >> start-demo-log.txt
if not "%code%"=="0" (echo Demo start failed. See start-demo-log.txt & pause & exit /b 1)
start "" http://localhost:8096
