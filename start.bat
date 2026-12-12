@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ============================================
echo               VIDRANA V7
echo ============================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher was not found. Install Python 3.10 or newer.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
  if errorlevel 1 goto failed
)
call ".venv\Scripts\activate.bat"
python -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
python app.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo VIDRANA could not start. Check the error above.
pause
exit /b 1
