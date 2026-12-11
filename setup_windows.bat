@echo off
setlocal
cd /d "%~dp0"

echo Creating a local virtual environment...
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)

if not exist ".venv\Scripts\python.exe" (
    echo Could not create .venv. Install Python 3.9+ and try again.
    pause
    exit /b 1
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo.
echo Setup complete. Connect to the UGOT hotspot, then run run_greeter.bat
pause
