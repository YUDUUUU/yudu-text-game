@echo off
setlocal
cd /d "%~dp0"
where python.exe >nul 2>nul
if errorlevel 1 goto use_launcher
python.exe -B game.py local
goto finish
:use_launcher
py -3 -B game.py local
:finish
if errorlevel 1 pause
