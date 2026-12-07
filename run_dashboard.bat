@echo off
python main.py
if errorlevel 1 exit /b %errorlevel%
python serve_dashboard.py
