@echo off
rem Wrapper so PowerShell's execution policy does not block fe.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0fe.ps1" %*
exit /b %ERRORLEVEL%
