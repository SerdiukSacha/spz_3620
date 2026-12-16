@echo off
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py
) else (
    where py >nul 2>&1
    if errorlevel 1 (
        python main.py
    ) else (
        py -3 main.py
    )
)
if errorlevel 1 echo Check Python 3 installation and the error above.
pause
