@echo off
setlocal
cd /d "%~dp0"
echo === Explorateur S3 : Construction Windows (Go + Wails v2) ===

where go >nul 2>nul
if %errorlevel% neq 0 (
    echo Erreur: Go est introuvable. Installez Go depuis https://go.dev/dl/
    exit /b 1
)

where npm >nul 2>nul
if %errorlevel% neq 0 (
    echo Erreur: Node.js/npm est introuvable. Installez Node.js depuis https://nodejs.org/
    exit /b 1
)

where wails >nul 2>nul
if %errorlevel% neq 0 (
    echo Installation de Wails CLI...
    go install github.com/wailsapp/wails/v2/cmd/wails@latest
)

echo Compilation avec Wails...
wails build %*
if %errorlevel% neq 0 (
    echo ECHEC de la construction.
    exit /b 1
)

echo.
echo ==> Application prête dans build\bin\Explorateur S3.exe
exit /b 0
