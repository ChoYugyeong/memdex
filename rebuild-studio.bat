@echo off
setlocal
title Memdex Studio - Rebuild
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\windows\rebuild-studio.ps1" %*
set "build_exit=%errorlevel%"
endlocal & exit /b %build_exit%
