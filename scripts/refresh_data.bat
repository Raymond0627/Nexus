@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. See README.md setup.
    pause
    exit /b 1
)

echo Refreshing universe and missing candle history...
".venv\Scripts\python.exe" -m nexus.cli refresh-universe
".venv\Scripts\python.exe" -m nexus.cli download --days 365 --missing
".venv\Scripts\python.exe" -m nexus.cli features
".venv\Scripts\python.exe" -m nexus.cli health

echo.
echo [refresh] exited with code %ERRORLEVEL%
pause
