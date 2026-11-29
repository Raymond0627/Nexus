@echo off
setlocal
cd /d "%~dp0.."

echo Stopping NEXUS API (8000) and dashboard (5173) listeners...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "foreach ($port in 8000,5173) { $pids = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; foreach ($id in $pids) { if ($id -and $id -ne 0) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue; Write-Host ('stopped PID ' + $id + ' on port ' + $port) } } }"

echo Done.
powershell -NoProfile -Command "Start-Sleep -Seconds 2"
