@echo off
rem One-click launcher. All messages are printed by the PowerShell script.
cd /d "%~dp0"
title DataInsight A2A Demo
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0demo\start-demo.ps1"
