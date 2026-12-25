@echo off
rem NOT TESTED on a real Windows computer yet; see KNOWN_LIMITATIONS.md.
cd /d "%~dp0"
if not exist envs\app\Scripts\python.exe (echo Run scripts\setup.ps1 first.& exit /b 1)
if "%~1"=="" (envs\app\Scripts\python.exe -m bangla_voice studio) else (envs\app\Scripts\python.exe -m bangla_voice %*)
