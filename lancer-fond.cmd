@echo off
rem Lance Job Hunter sans fenetre (appele par demarrer-discret.vbs). Le journal va dans %USERPROFILE%\.jobhunter\journal.txt
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.jobhunter\venv"
set "PY=%USERPROFILE%\.jobhunter\venv\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
(
  where uv >nul 2>nul && uv sync --no-dev --inexact --quiet
  set "PYTHONPATH=%~dp0src"
  "%PY%" -m jobhunter
) > "%USERPROFILE%\.jobhunter\journal.txt" 2>&1
