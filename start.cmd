@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "launcher=python"
where.exe py.exe >nul 2>&1 && set "launcher=py -3"
if exist "runtime\python.exe" set "launcher=runtime\python.exe"
if /i "%~1"=="--word-count" (
    %launcher% -B -X utf8 examples\word_count.py
) else (
    %launcher% -B -X utf8 hub.py --open %*
)
if errorlevel 1 (
    echo.
    echo Check the message above. The source archive requires Python 3.10 or newer.
    echo For a bundled Python, choose the Windows x64 or ARM64 ZIP from GitHub Releases.
    pause
    exit /b 1
)
