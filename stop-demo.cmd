@echo off
rem Stops the demo. Its sample data stays until you run: docker compose -f docker-compose.demo.yml down -v
cd /d "%~dp0"
docker compose -f docker-compose.demo.yml stop
pause
