@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run_Qwen_Local.ps1"
exit /b %ERRORLEVEL%
