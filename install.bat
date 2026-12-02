@echo off
setlocal enabledelayedexpansion
title EarthToHoI4 - Install
cd /d "%~dp0"

echo.
echo  ======================================================
echo    EarthToHoI4 - installation
echo  ======================================================
echo.
echo  This window installs what the tool needs to run.
echo  It downloads no map data: the tool's own Download tab
echo  does that later.
echo.

rem ---- 1. find Python (the py launcher first, then python) ----------------
set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY (
    python -c "import sys" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo  [X] Python is not installed.
    echo.
    echo      EarthToHoI4 needs Python 3.11 or newer.
    echo      Get it from https://www.python.org/downloads/
    echo      and TICK "Add python.exe to PATH" in the installer,
    echo      then run this file again.
    echo.
    choice /c YN /n /m "      Open the download page now? [Y/N] "
    if !errorlevel! equ 1 start "" https://www.python.org/downloads/
    goto :done
)
for /f "delims=" %%v in ('%PY% -c "import sys; print(sys.version.split()[0])"') do set "V=%%v"

rem ---- 2. check its version ----------------------------------------------
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 (
    echo  [X] Python !V! is too old - 3.11 or newer is needed.
    echo      Get it from https://www.python.org/downloads/
    echo      and run this file again.
    echo.
    choice /c YN /n /m "      Open the download page now? [Y/N] "
    if !errorlevel! equ 1 start "" https://www.python.org/downloads/
    goto :done
)
echo  [1/3] Python !V! found.
echo.

rem ---- 3. the Python packages --------------------------------------------
echo  [2/3] Installing the Python packages it needs...
echo        A few minutes the first time.
echo.
%PY% -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo.
    echo  [X] The packages could not be installed.
    echo      Check your internet connection and run this file again.
    echo      If it keeps failing, copy the lines above into an issue at
    echo      https://github.com/EdouardSaladier/EarthToHoI4/issues
    goto :done
)
echo.

rem ---- 4. a shortcut on the desktop --------------------------------------
echo  [3/3] Putting an "EarthToHoI4" shortcut on your desktop...
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=powershell"
"%PS%" -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'EarthToHoI4.lnk')); $s.TargetPath=(Join-Path $PWD 'start_webui.bat'); $s.WorkingDirectory=$PWD.Path; $s.IconLocation='shell32.dll,220'; $s.Description='EarthToHoI4 map tool'; $s.Save()" >nul 2>&1
if errorlevel 1 goto :noshortcut
echo        Done.
goto :installed
:noshortcut
echo        Could not make one - no matter: start_webui.bat in
echo        this folder starts the tool just the same.

:installed
echo.
echo  ======================================================
echo    Installed.
echo.
echo    To use the tool: double-click EarthToHoI4 on your
echo    desktop, or start_webui.bat in this folder. It opens
echo    in your web browser.
echo.
echo    First time: start with the Download tab and press
echo    "Download all" - about 20 GB, it takes a while.
echo  ======================================================
echo.
choice /c YN /n /m "  Start EarthToHoI4 now? [Y/N] "
if !errorlevel! equ 1 start "" "%~dp0start_webui.bat"

:done
echo.
echo  Press any key to close this window.
pause >nul
endlocal
