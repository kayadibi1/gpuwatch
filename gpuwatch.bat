@echo off
REM gpuwatch one-click launcher.
REM Opens dashboard + ensures daemon is running.

setlocal
cd /d "%~dp0"

echo [gpuwatch] launching from %cd%
echo.

REM File Explorer double-click uses a narrower PATH than a terminal, so uv
REM may not be found even if it works from PowerShell. Probe for it and
REM fall back to the standard install location under %USERPROFILE%.
set "UV_EXE="
where uv >nul 2>nul
if %ERRORLEVEL%==0 (
    set "UV_EXE=uv"
) else if exist "%USERPROFILE%\.local\bin\uv.exe" (
    set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
) else if exist "%USERPROFILE%\AppData\Roaming\uv\uv.exe" (
    set "UV_EXE=%USERPROFILE%\AppData\Roaming\uv\uv.exe"
)

if "%UV_EXE%"=="" (
    echo ERROR: uv.exe not found on PATH or in default install locations.
    echo Install uv from https://docs.astral.sh/uv/ or add it to PATH.
    echo.
    pause
    exit /b 1
)

echo [gpuwatch] using uv: %UV_EXE%
echo [gpuwatch] starting GUI server - browser will open at http://127.0.0.1:8765
echo [gpuwatch] close this window to stop the GUI (the background daemon keeps running)
echo.

REM Capture output to logs\launcher.log so we can see errors after the
REM window closes. 2>&1 merges stderr into stdout; the `call` + redirect
REM keeps ERRORLEVEL accurate.
if not exist logs mkdir logs
call "%UV_EXE%" run gpuwatch gui > logs\launcher.log 2>&1
set "RC=%ERRORLEVEL%"
echo --- logs\launcher.log ---
type logs\launcher.log
echo --- end log ---

echo.
if not "%RC%"=="0" (
    echo [gpuwatch] exited with code %RC%.
) else (
    echo [gpuwatch] exited cleanly.
)
echo.
pause
endlocal
