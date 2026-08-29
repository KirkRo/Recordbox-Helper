@echo off
rem Latin only on purpose: cmd.exe reads bat files in the system codepage and
rem Cyrillic text breaks both lines and goto labels. Everything a human reads is
rem drawn by the application itself.
cd /d "%~dp0"
if exist "dist\rbmate\rbmate.exe" (
  start "" "dist\rbmate\rbmate.exe"
  exit /b 0
)
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" -m rbmate
  exit /b 0
)
echo rbmate is not built or installed yet.
echo Run Ustanovka.bat first, or build the app with: .venv\Scripts\python.exe build_app.py
pause
