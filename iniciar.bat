@echo off
setlocal
chcp 65001 >nul
title Bot de Discord
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"

rem Primera vez: crea el entorno virtual e instala las dependencias.
if not exist "%PY%" call :setup || goto :fin

if not exist ".env" (
    echo [error] Falta el archivo .env
    echo         Copia .env.example como .env y pon tu DISCORD_TOKEN.
    goto :fin
)

where ffmpeg >nul 2>nul || echo [aviso] No encontré FFmpeg: el bot funcionará, pero sin música.

rem El bot corre con el Python del entorno virtual, que es donde están sus librerías.
"%PY%" -m bot

:fin
echo.
pause
exit /b

:setup
echo [setup] Creando entorno virtual, solo la primera vez...
py -3 -m venv .venv 2>nul
if not exist "%PY%" python -m venv .venv
if not exist "%PY%" (
    echo [error] No se pudo crear el entorno virtual. ¿Está Python instalado?
    exit /b 1
)
echo [setup] Instalando dependencias...
"%PY%" -m pip install --quiet --upgrade pip
"%PY%" -m pip install -r requirements.txt || exit /b 1
exit /b 0
