@echo off
rem Uninstaller for rbmate. Kept in plain latin letters on purpose:
rem cmd.exe misreads batch files that contain cyrillic text.
rem Runs with the system Python, not the one inside .venv, so nothing stays locked.
chcp 65001 >nul
title rbmate - udalenie
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

py -3 uninstall.py
if %errorlevel%==9009 goto fallback
goto done

:fallback
python uninstall.py
if %errorlevel%==9009 goto nopython
goto done

:nopython
echo.
echo   Python not found, so the script cannot run.
echo.
echo   Delete these folders by hand instead:
echo     %%APPDATA%%\rbmate
echo     %%LOCALAPPDATA%%\rbmate
echo     %%USERPROFILE%%\.cache\torch
echo   and then drag this whole folder to the Recycle Bin.
echo.
pause

:done
