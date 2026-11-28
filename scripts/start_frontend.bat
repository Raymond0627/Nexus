@echo off
setlocal
cd /d "%~dp0..\frontend"

if not exist "node_modules" (
    echo Installing frontend dependencies...
    cmd /c "npm install"
)

echo NEXUS Dashboard -> http://127.0.0.1:5173
cmd /c "npm run dev"

echo.
echo [nexus dashboard] exited with code %ERRORLEVEL%
pause
