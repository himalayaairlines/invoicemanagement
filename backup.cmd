@echo off
rem Backs up the REAL system: database dump and all documents, into the backups folder.
rem Copy the backups folder to another disk or a network share regularly.
cd /d "%~dp0"
if not exist backups mkdir backups
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set stamp=%%i
docker compose exec -T db pg_dump -U afin -d afin -Fc -f /tmp/backup.dump
if errorlevel 1 (echo Backup failed: is the system running? & pause & exit /b 1)
docker compose cp db:/tmp/backup.dump backups\db-%stamp%.dump
docker compose exec -T -u root api tar -czf /tmp/documents.tar.gz -C /data documents
docker compose cp api:/tmp/documents.tar.gz backups\documents-%stamp%.tar.gz
echo Backup written: backups\db-%stamp%.dump and backups\documents-%stamp%.tar.gz
pause
