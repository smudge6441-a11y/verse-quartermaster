@echo off
rem Double-click to build VerseQuartermaster.exe (and the zip) into the dist folder next to this file.
title Building Verse Quartermaster
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1"
echo.
if errorlevel 1 (
  echo Build FAILED - see the messages above.
) else (
  echo Done. Opening the dist folder...
  start "" "%~dp0dist"
)
echo.
pause
