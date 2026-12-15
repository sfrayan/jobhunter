@echo off
chcp 65001 >nul
rem Demarre Job Hunter. La premiere fois, lancez d'abord installer.ps1 (clic droit, Executer avec PowerShell).
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.jobhunter\venv"
set "PY=%USERPROFILE%\.jobhunter\venv\Scripts\python.exe"
cd /d "%~dp0"
rem Met a jour les bibliotheques si le projet a change (rapide quand tout est a jour).
where uv >nul 2>nul && uv sync --no-dev --inexact --quiet
if not exist "%PY%" (
  echo Job Hunter n'est pas encore installe : clic droit sur installer.ps1, puis Executer avec PowerShell.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0src"
"%PY%" -m jobhunter --ouvrir
pause
