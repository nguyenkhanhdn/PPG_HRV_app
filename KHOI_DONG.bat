@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv_ppg191\Scripts\python.exe"
if exist "%PY%" goto check
if exist "C:\Python314\python.exe" (
  "C:\Python314\python.exe" -m venv .venv_ppg191
) else (
  python -m venv .venv_ppg191
)
if errorlevel 1 goto fail
:check
"%PY%" -c "import flask, sklearn, openpyxl, pandas, scipy, tzdata; assert sklearn.__version__ == '1.9.1'" >nul 2>&1
if not errorlevel 1 goto verify
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto fail
:verify
"%PY%" -m ml.runtime
if errorlevel 1 goto fail
"%PY%" run.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Loi khoi dong. Xem thong bao o tren va HUONG_DAN.md
pause
exit /b 1
