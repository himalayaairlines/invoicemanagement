@echo off
rem Saves why the last start failed to diagnose-log.txt (read-only: changes nothing).
cd /d "%~dp0"
echo [%date% %time%] Diagnose > diagnose-log.txt
docker compose ps -a >> diagnose-log.txt 2>&1
echo ---- init logs >> diagnose-log.txt
docker compose logs --no-color --tail 80 init >> diagnose-log.txt 2>&1
echo ---- volumes >> diagnose-log.txt
docker volume ls >> diagnose-log.txt 2>&1
echo DONE >> diagnose-log.txt
