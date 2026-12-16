@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3.11 -m venv .venv
if not errorlevel 1 goto deps
:fallback
python -m venv .venv
if errorlevel 1 goto problem
:deps
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets,reportlab,openpyxl" >nul 2>nul
if not errorlevel 1 goto run
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto problem
:run
".venv\Scripts\python.exe" main.py
if errorlevel 1 goto problem
exit /b 0
:problem
echo Launch failed. Check Python 3.11 x64, internet access and the error above.
pause
exit /b 1
