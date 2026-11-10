@echo off
rem Stops the demo services started by this project. Pass -StopDatabase to also stop MySQL.
cd /d "%~dp0"
title Stop DataInsight Demo
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0demo\stop-demo.ps1" %*
