@echo off
setlocal
cd /d "%~dp0..\frontend"

if not exist "node_modules" (
    echo Installing frontend dependencies...
    cmd /c "npm install"
)

echo Building the production dashboard...
cmd /c "npm run build"
if errorlevel 1 (
    echo [ERROR] Production build failed.
    pause
    exit /b 1
)

echo NEXUS Dashboard ^(production^) -^> http://127.0.0.1:5173
cmd /c "npm run preview -- --host 127.0.0.1 --port 5173"

echo.
echo [nexus dashboard] exited with code %ERRORLEVEL%
pause
