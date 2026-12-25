@rem SPDX-License-Identifier: AGPL-3.0-only
@echo off
rem Installs the launcher: scripts\Install-IronsightPlayer.ps1 has the steps.
setlocal
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "INSTALLER=%~dp0scripts\Install-IronsightPlayer.ps1"
if exist "%INSTALLER%" goto server
"%PS%" -NoProfile -STA -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName System.Windows.Forms; [void][Windows.Forms.MessageBox]::Show('This file was started from inside the ZIP. Close it, right-click the ZIP, choose Extract All, and start Install Ironsight.cmd in the new folder.', 'Ironsight')"
exit /b 2

:server
rem The download itself is made for no server yet: its certificate is all zeros. Play alone and Host a server fill it in.
"%SystemRoot%\System32\findstr.exe" /c:"00000000000000000000000000000000" "%~dp0client\ironsight-endpoints.json" >nul 2>nul
if errorlevel 1 goto install
echo This file is for a ZIP that a friend who hosts a server sent you.
echo.
echo To play on this PC, close this window and double-click "Play alone.cmd" in the
echo same folder. If your friends should join, take "Host a server.cmd".
echo.
pause
exit /b 2

:install
"%PS%" -NoProfile -STA -ExecutionPolicy Bypass -File "%INSTALLER%"
if not errorlevel 1 exit /b 0
echo.
echo The installation did not finish. Please read the message above, or send a screenshot of it to whoever helps you.
pause
exit /b 1
