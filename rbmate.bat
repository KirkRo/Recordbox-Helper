@echo off
rem Launcher for rbmate. Kept in plain latin letters on purpose:
rem cmd.exe misreads batch files that contain cyrillic text.
chcp 65001 >nul
title rbmate
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo   Please run "Ustanovka.bat" first.
    echo.
    pause
    exit /b 1
)

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
.venv\Scripts\python.exe -m rbmate.menu
