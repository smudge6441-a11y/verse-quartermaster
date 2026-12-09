@echo off
rem Double-click to run Install-Certificate.ps1 (PowerShell blocks .ps1 files by default)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Certificate.ps1"
pause
