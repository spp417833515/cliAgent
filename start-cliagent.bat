@echo off
title cliAgent
setlocal
set "PROJ=%~dp0"
if "%PROJ:~-1%"=="\" set "PROJ=%PROJ:~0,-1%"
rem Stable token in data\.devtoken (data is git-ignored); reused across launches so refresh/restart won't 401. Generated on first run.
if not exist "%PROJ%\data" mkdir "%PROJ%\data"
if exist "%PROJ%\data\.devtoken" (
  set /p TOKEN=<"%PROJ%\data\.devtoken"
) else (
  for /f %%t in ('powershell -NoProfile -Command "(New-Guid).Guid"') do set "TOKEN=%%t"
  >"%PROJ%\data\.devtoken" echo %TOKEN%
)
set "URL=http://localhost:5173/?token=%TOKEN%"

echo Stopping old processes (ports 8000 / 5173) ...
powershell -NoProfile -Command "foreach($p in 8000,5173){ Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }"
rem Close leftover service windows from a previous run (cmd /k stays open, so clean by title or they pile up).
taskkill /F /T /FI "WINDOWTITLE eq cliAgent-backend*" >nul 2>&1
taskkill /F /T /FI "WINDOWTITLE eq cliAgent-frontend*" >nul 2>&1
ping -n 2 127.0.0.1 >nul

echo Starting backend :8000 ...
rem Quoted set, no trailing space (a trailing space gets into the token and the backend always 401s); child inherits this env var.
set "CLIAGENT_TOKEN=%TOKEN%"
rem cmd /k keeps the service window open with live logs; if the process crashes it does NOT auto-close, so the error stays readable.
start "cliAgent-backend" /d "%PROJ%" cmd /k ".venv\Scripts\python.exe -m uvicorn cliagent.serving.app:app --host 127.0.0.1 --port 8000"
echo Starting frontend :5173 ...
start "cliAgent-frontend" /d "%PROJ%\web" cmd /k "npm run dev"

echo Waiting for services (up to ~25s) ...
powershell -NoProfile -Command "for($i=0;$i -lt 50;$i++){ try{ $b=Invoke-RestMethod 'http://127.0.0.1:8000/api/health' -TimeoutSec 1 }catch{ $b=$null }; $v=Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue; if($b -and $v){ exit 0 }; Start-Sleep -Milliseconds 500 }; exit 1"
if errorlevel 1 goto :failed

echo Opening %URL%
start "" "%URL%"
echo.
echo ================================================================
echo   [OK] cliAgent started.   backend :8000   frontend :5173
echo   Services run in two windows: cliAgent-backend / cliAgent-frontend
echo   Closing THIS window does NOT stop them.
echo   To stop the app, close those two service windows.
echo   This window auto-closes in 8s (press any key to close now)...
echo ================================================================
timeout /t 8
endlocal
exit /b 0

:failed
echo.
echo ================================================================
echo   [FAILED] services did not come up within ~25s.
echo   Open the two service windows and read the error:
echo     cliAgent-backend  /  cliAgent-frontend
echo   Manual backend check: http://127.0.0.1:8000/api/health
echo   This window stays open. Press any key to close.
echo ================================================================
echo.
pause
endlocal
exit /b 1
