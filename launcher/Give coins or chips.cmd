@rem SPDX-License-Identifier: AGPL-3.0-only
@echo off
setlocal
title Ironsight - Give coins or chips
cd /d "%~dp0"
if not exist "%~dp0runtime\python.exe" goto notextracted
if not exist "%~dp0src\ironsight_host.py" goto notextracted
"%~dp0runtime\python.exe" -I -B -X utf8 "%~dp0src\ironsight_host.py" gift
if errorlevel 1 goto failed
echo.
pause
exit /b 0

:notextracted
echo Some files are missing next to this one.
echo.
echo Close this window, right-click the ZIP you downloaded, choose Extract All,
echo open the extracted folder and start "Give coins or chips.cmd" there.
echo.
pause
exit /b 2

:failed
echo.
pause
exit /b 1
