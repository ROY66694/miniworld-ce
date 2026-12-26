@echo off
rem Launch the "AI action log" always-on-top overlay (PowerShell + WinForms).
start "" powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0actlog_viewer.ps1"