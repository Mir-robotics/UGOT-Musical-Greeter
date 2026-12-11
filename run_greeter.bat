@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" musical_greeter.py %*
) else (
    python musical_greeter.py %*
)

echo.
pause
