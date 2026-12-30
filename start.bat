@echo off
chcp 65001 >nul
title SQLPilot Local Launcher
echo ============================================================
echo   SQLPilot - Database Schema Inspector and QA SQL Workbench
echo   URL: http://127.0.0.1:8780/
echo ============================================================
cd /d "%~dp0"
start "" "http://127.0.0.1:8780/"
python server.py --port 8780
pause
