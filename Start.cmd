@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
where uv >nul 2>&1
if not errorlevel 1 (
    uv run --locked -m spirepilot.launch %*
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m spirepilot.launch %*
) else (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m spirepilot.launch %*
    ) else (
        py -3 -m spirepilot.launch %*
    )
)
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
