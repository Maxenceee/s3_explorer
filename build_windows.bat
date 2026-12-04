@echo off
setlocal
cd /d "%~dp0"
echo === Explorateur S3 : construction Windows ===

if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv 2>nul || python -m venv .venv || goto :error
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install --timeout=10000 --upgrade pip >nul
"%PY%" -m pip install --timeout=10000 -r requirements.txt || goto :error
"%PY%" build.py --mode local %* || goto :error

echo.
echo Application : dist\Explorateur S3\Explorateur S3.exe
exit /b 0

:error
echo.
echo ECHEC de la construction : voir le message ci-dessus.
exit /b 1
