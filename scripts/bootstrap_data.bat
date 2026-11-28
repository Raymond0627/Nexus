@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. See README.md setup.
    pause
    exit /b 1
)

echo Initialising database, universe, candles, and features...
".venv\Scripts\python.exe" -m nexus.cli bootstrap --days 365

echo.
echo [bootstrap] exited with code %ERRORLEVEL%
pause
