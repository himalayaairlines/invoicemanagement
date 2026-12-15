@echo off
rem Lists Docker containers and the ports in use on this PC into ports-log.txt.
cd /d "%~dp0"
echo === docker ps -a === > ports-log.txt
docker ps -a --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" >> ports-log.txt 2>&1
echo === listening ports === >> ports-log.txt
netstat -ano -p TCP | findstr LISTENING >> ports-log.txt 2>&1
echo DONE >> ports-log.txt
