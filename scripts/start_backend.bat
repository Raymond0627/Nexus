@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. See README.md setup.
    pause
    exit /b 1
)

echo NEXUS API -> http://127.0.0.1:8000
echo Docs      -> http://127.0.0.1:8000/docs
".venv\Scripts\python.exe" -m uvicorn nexus.main:app --host 127.0.0.1 --port 8000

echo.
echo [nexus api] exited with code %ERRORLEVEL%
pause
