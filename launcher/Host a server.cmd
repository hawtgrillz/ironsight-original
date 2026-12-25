@rem SPDX-License-Identifier: AGPL-3.0-only
@echo off
setlocal
title Ironsight - Host a server
cd /d "%~dp0"
if not exist "%~dp0runtime\python.exe" goto notextracted
if not exist "%~dp0src\ironsight_host.py" goto notextracted
"%~dp0runtime\python.exe" -I -B -X utf8 "%~dp0src\ironsight_host.py" host %1
if errorlevel 1 goto failed
exit /b 0

:notextracted
echo Some files are missing next to this one.
echo.
echo Close this window, right-click the ZIP you downloaded, choose Extract All,
echo open the extracted folder and start "Host a server.cmd" there.
echo.
pause
exit /b 2

:failed
echo.
pause
exit /b 1
