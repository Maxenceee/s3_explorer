@echo off
setlocal
cd /d "%~dp0"
echo === Explorateur S3 : construction Windows ===

rem 1. Environnement Python isole (cree une seule fois)
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv 2>nul || python -m venv .venv || goto :error
)
set "PY=.venv\Scripts\python.exe"

rem 2. Dependances
"%PY%" -m pip install --upgrade pip >nul
"%PY%" -m pip install -r requirements.txt || goto :error

rem 3. Construction (dossier autonome, sans console)
"%PY%" -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name "Explorateur S3" ^
    --icon "assets\app.ico" ^
    --add-data "assets;assets" ^
    --collect-data customtkinter ^
    --collect-all tkinterdnd2 ^
    s3_explorer.py || goto :error

rem 4. Archive prete a copier (cle USB, partage reseau...)
powershell -NoProfile -Command "Compress-Archive -Path 'dist\Explorateur S3' -DestinationPath 'dist\Explorateur-S3-Windows.zip' -Force" || goto :error

echo.
echo Termine.
echo   Application : dist\Explorateur S3\Explorateur S3.exe
echo   Archive     : dist\Explorateur-S3-Windows.zip
exit /b 0

:error
echo.
echo ECHEC de la construction : voir le message ci-dessus.
exit /b 1
