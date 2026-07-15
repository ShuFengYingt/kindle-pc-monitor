@echo off
set "ROOT=%~dp0..\.."
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\Install.ps1" -EnableColorfulLighting
if errorlevel 1 pause
