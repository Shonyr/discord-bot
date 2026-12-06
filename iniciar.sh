#!/usr/bin/env bash
# Lanzador para Linux / macOS / Raspberry Pi.
#   ./iniciar.sh             -> inicia el bot
#   ./iniciar.sh actualizar  -> actualiza discord.py, yt-dlp y demás dependencias
set -e
cd "$(dirname "$0")"

PY=.venv/bin/python

# Primera vez: crea el entorno virtual e instala las dependencias.
if [ ! -x "$PY" ]; then
    echo "[setup] Creando entorno virtual, solo la primera vez..."
    python3 -m venv .venv
    echo "[setup] Instalando dependencias..."
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install -r requirements.txt
fi

if [ "$1" = "actualizar" ]; then
    echo "Actualizando dependencias..."
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install --upgrade -r requirements.txt
    echo "Listo."
    exit 0
fi

if [ ! -f .env ]; then
    echo "[error] Falta el archivo .env"
    echo "        Copia .env.example como .env y pon tu DISCORD_TOKEN."
    exit 1
fi

command -v ffmpeg >/dev/null || echo "[aviso] No encontré FFmpeg: el bot funcionará, pero sin música."

# El bot corre con el Python del entorno virtual, que es donde están sus librerías.
exec "$PY" -m bot
