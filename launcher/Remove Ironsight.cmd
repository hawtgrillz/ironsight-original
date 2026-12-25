@rem SPDX-License-Identifier: AGPL-3.0-only
@echo off
rem Takes the launcher off this PC and gives the game its own files back: scripts\Remove-Ironsight.ps1 has the steps.
rem If the game isn't found: type its folder behind the name, in quotes.
setlocal
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "REMOVE=%~dp0scripts\Remove-Ironsight.ps1"
if not exist "%REMOVE%" goto notextracted
if "%~1"=="" goto plain
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%REMOVE%" -GameRoot "%~1"
goto done

:plain
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%REMOVE%"

:done
echo.
pause
exit /b

:notextracted
echo Some files are missing next to this one. Unpack the whole ZIP, and start "Remove Ironsight.cmd" in the new folder.
echo.
pause
exit /b 2
