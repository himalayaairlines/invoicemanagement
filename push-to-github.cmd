@echo off
rem Pushes this project's code to https://github.com/himalayaairlines/invoicemanagement
rem using the Git and GitHub login of this PC. What happens is written to push-log.txt.
cd /d "%~dp0"
set LOG=%~dp0push-log.txt
echo [%date% %time%] Pushing to GitHub > "%LOG%"
where git >> "%LOG%" 2>&1
if errorlevel 1 (echo RESULT=GIT_NOT_INSTALLED>> "%LOG%" & goto end)
if not exist .git (git init -b main >> "%LOG%" 2>&1)
git config user.name >nul 2>&1
if errorlevel 1 (echo RESULT=GIT_NAME_NOT_SET>> "%LOG%" & goto end)
git config user.email >nul 2>&1
if errorlevel 1 (echo RESULT=GIT_EMAIL_NOT_SET>> "%LOG%" & goto end)
git remote get-url origin >nul 2>&1
if errorlevel 1 (git remote add origin https://github.com/himalayaairlines/invoicemanagement.git >> "%LOG%" 2>&1) else (git remote set-url origin https://github.com/himalayaairlines/invoicemanagement.git >> "%LOG%" 2>&1)
git add -A >> "%LOG%" 2>&1
git -c core.safecrlf=false commit -q -F push-message.txt >> "%LOG%" 2>&1
git branch -M main >> "%LOG%" 2>&1
git push -u origin main >> "%LOG%" 2>&1
if errorlevel 1 (echo RESULT=PUSH_FAILED>> "%LOG%") else (echo RESULT=PUSHED>> "%LOG%")
git log --oneline -1 >> "%LOG%" 2>&1
git ls-files | find /c /v "" >> "%LOG%" 2>&1
:end
echo [%date% %time%] Done >> "%LOG%"
