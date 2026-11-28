@echo off
setlocal
cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. See README.md setup.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pytest -v
echo.
pause
