@echo off
rem Double-click to send the project to GitHub. Use run.bat first.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Double-click run first, so the project gets set up.
) else (
  .venv\Scripts\python.exe publish.py
)
pause
