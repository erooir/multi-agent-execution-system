@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Hangzhi
powershell.exe -NoProfile -File "%~dp0scripts\start.ps1" -BuildIfNeeded
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo Please check the message above, then start Hangzhi again.
if /i not "%~1"=="--no-pause" pause
exit /b %RESULT%
