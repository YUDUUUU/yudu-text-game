@echo off
setlocal
cd /d "%~dp0"
where python.exe >nul 2>nul
if errorlevel 1 goto use_launcher
python.exe -B edit_save.py %*
goto finish
:use_launcher
py -3 -B edit_save.py %*
:finish
if errorlevel 1 pause
