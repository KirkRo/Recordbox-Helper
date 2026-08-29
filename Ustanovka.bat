@echo off
rem Installer for rbmate. Kept in plain latin letters on purpose:
rem cmd.exe misreads batch files that contain cyrillic text.
chcp 65001 >nul
title rbmate - ustanovka
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

py -3 install.py
if %errorlevel%==9009 goto nopython
if %errorlevel%==0 goto done

python install.py
if %errorlevel%==9009 goto nopython
goto done

:nopython
echo.
echo   Python is not installed.
echo.
echo   1. Open https://www.python.org/downloads/
echo   2. Press the big yellow "Download Python" button
echo   3. Run the downloaded file
echo   4. IMPORTANT: tick "Add python.exe to PATH" at the bottom
echo   5. Press "Install Now" and wait
echo   6. Run this file again
echo.
pause

:done
