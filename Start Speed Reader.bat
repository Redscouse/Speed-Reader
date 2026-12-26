@echo off
setlocal
title Speed Reader
cd /d "%~dp0"
if not exist "speed_reader.py" (
  echo Please right-click the zip file, choose "Extract All", and run this from the new folder.
  pause
  exit /b 1
)
set "HOME_DIR=%LOCALAPPDATA%\SpeedReader"
set "VPY=%HOME_DIR%\venv\Scripts\python.exe"
set "VPYW=%HOME_DIR%\venv\Scripts\pythonw.exe"

if not exist "%VPY%" goto setup
fc /b requirements.txt "%HOME_DIR%\installed.txt" >nul 2>&1
if errorlevel 1 goto setup
goto run

:setup
set "PY="
py -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto install
python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto install
echo Speed Reader needs Python 3.10 or newer, which was not found on this computer.
echo.
echo Install it by typing this in a Terminal window, then run this file again:
echo.
echo     winget install Python.Python.3.13
echo.
pause
exit /b 1

:install
echo Setting up Speed Reader. This happens once and takes a minute or two...
if not exist "%HOME_DIR%" mkdir "%HOME_DIR%"
%PY% -m venv "%HOME_DIR%\venv"
if errorlevel 1 goto failed
"%VPY%" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt "%HOME_DIR%\installed.txt" >nul

:run
start "" "%VPYW%" "%~dp0speed_reader.py"
exit /b 0

:failed
echo.
echo Setup did not finish. Check your internet connection and run this file again.
echo If it keeps failing, copy the text above and send it to Claude.
pause
exit /b 1
