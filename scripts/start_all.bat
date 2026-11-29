@echo off
setlocal
cd /d "%~dp0.."

echo Starting NEXUS API and production dashboard in separate windows...
start "NEXUS API" cmd /k call "%~dp0start_backend.bat"
powershell -NoProfile -Command "Start-Sleep -Seconds 3"
start "NEXUS Dashboard" cmd /k call "%~dp0start_frontend_prod.bat"

echo.
echo API:       http://127.0.0.1:8000/docs
echo Dashboard: http://127.0.0.1:5173
powershell -NoProfile -Command "Start-Sleep -Seconds 4"
