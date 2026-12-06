@echo off
setlocal
chcp 65001 >nul
title Actualizar bot de Discord
cd /d "%~dp0"

rem Úsalo cuando /play deje de funcionar o el bot no conecte a voz:
rem casi siempre se arregla actualizando yt-dlp y discord.py.

set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [error] Aún no existe el entorno virtual. Ejecuta primero iniciar.bat
    goto :fin
)

echo Actualizando dependencias...
"%PY%" -m pip install --quiet --upgrade pip
"%PY%" -m pip install --upgrade -r requirements.txt && echo. && echo Listo.

:fin
echo.
pause
