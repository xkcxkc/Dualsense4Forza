@echo off
REM Forza Motorsport DualSense v2 launcher (Windows)
setlocal
cd /d "%~dp0"

set "ARGS=%*"
set "CONSOLE_MODE=0"
echo %ARGS% | findstr /I /C:"--no-gui" /C:"--debug" >nul
if not errorlevel 1 set "CONSOLE_MODE=1"

if "%CONSOLE_MODE%"=="1" (
    if exist ".venv\Scripts\python.exe" (
        ".venv\Scripts\python.exe" "main.py" %*
        exit /b %ERRORLEVEL%
    )
    where uv >nul 2>nul
    if errorlevel 1 (
        echo Neither .venv nor uv was found.
        pause & exit /b 1
    )
    uv run python "main.py" %*
    exit /b %ERRORLEVEL%
)

set "EXTRA_FLAG=--show"
echo %ARGS% | findstr /I /C:"--minimized" >nul
if not errorlevel 1 set "EXTRA_FLAG="

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "main.py" %EXTRA_FLAG% %*
    exit /b 0
)

where uv >nul 2>nul
if errorlevel 1 (
    echo Neither .venv\Scripts\pythonw.exe nor uv was found.
    pause & exit /b 1
)
start "" uv run pythonw "main.py" %EXTRA_FLAG% %*
exit /b 0
