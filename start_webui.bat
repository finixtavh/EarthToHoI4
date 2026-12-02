@echo off
cd /d "%~dp0"
start "EarthToHoI4" python src\app.py
rem Wait for the server to answer before opening the page: it spends a few
rem seconds importing numpy / scipy, and a browser pointed at the port too
rem early lands on "can't reach this site". Polled once a second rather than
rem slept through, so a fast machine waits one second and a slow one as long
rem as it needs, up to half a minute.
set /a _tries=0
:waitport
set /a _tries+=1
timeout /t 1 /nobreak >nul
netstat -an 2>nul | findstr /c:"127.0.0.1:5000" | findstr /i "LISTENING" >nul 2>&1
if errorlevel 1 if %_tries% lss 30 goto waitport
start "" http://127.0.0.1:5000
