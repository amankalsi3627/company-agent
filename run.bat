@echo off
rem Double-click to run the pipeline once on this computer.
cd /d "%~dp0"

call :find_python
if defined PY goto have_python
echo This project needs Python 3.12 or newer. Your current version can stay as it is.
where winget >nul 2>nul
if errorlevel 1 goto manual
choice /c YN /m "Install Python 3.13 now from the official source"
if errorlevel 2 goto manual
winget install --exact --id Python.Python.3.13 --source winget --scope user
call :find_python
if defined PY goto have_python
:manual
echo.
echo Please install Python 3.13 from https://www.python.org/downloads/windows/
echo Tick "Add python.exe to PATH" on the first screen, then double-click run again.
goto end

:have_python
if not exist .env %PY% setup_keys.py
if not exist .env goto failed
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if not exist .venv\Scripts\python.exe goto failed
echo Checking packages. The first time takes a few minutes...
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements-web.txt -r requirements-worker.txt
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m playwright install chromium
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m agent.pipeline
if errorlevel 1 goto failed
echo.
echo Finished. Open your Google Sheet to see the verdicts.
goto end

:failed
echo.
echo Something went wrong. Copy the message above, remove any keys, and share it.
:end
pause
exit /b

:find_python
set "PY="
call :try py -3.13
call :try py -3.12
call :try py -3
call :try python
call :try "%LocalAppData%\Programs\Python\Python313\python.exe"
call :try "%LocalAppData%\Programs\Python\Python312\python.exe"
call :try "%ProgramFiles%\Python313\python.exe"
exit /b

:try
if defined PY exit /b
%* -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 set PY=%*
exit /b
