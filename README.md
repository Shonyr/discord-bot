# Bot de Discord personal

Bot modular en Python hecho con [discord.py](https://discordpy.readthedocs.io/), pensado como base ligera para un servidor entre amigos y fácil de ampliar con nuevos módulos (*cogs*).

## Funcionalidades

- **General**: `/ping`, `/8ball`, `/dado`, `/moneda`, `/ayuda` (generado automáticamente).
- **Música**: reproductor por servidor con `yt-dlp` y `FFmpeg` (`/play` con búsqueda, enlaces y playlists, `/pausa`, `/continuar`, `/saltar`, `/detener`, `/sonando`, `/cola`, `/quitar`, `/mover`, `/aleatorio`, `/limpiar`, `/repetir`, `/volumen`, `/unirse`, `/salir`). Se desconecta solo tras 5 min de inactividad o 30 s solo en el canal.
- **Admin** *(solo el dueño del bot)*: `/recargar` (recarga módulos en caliente), `/sincronizar` y `/modulos`.

## Requisitos

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) en el `PATH` *(solo para música; en Windows: `winget install Gyan.FFmpeg`)*

## Instalación y uso

1. **Crea el bot en Discord**
   - En el [Developer Portal](https://discord.com/developers/applications) crea una aplicación, ve a **Bot** y genera el token.
   - En **OAuth2 → URL Generator** marca los scopes `bot` y `applications.commands` con permisos `View Channels`, `Send Messages`, `Embed Links`, `Connect` y `Speak`, e invita el bot a tu servidor.

2. **Configura las variables de entorno**
   - Copia `.env.example` como `.env` y completa `DISCORD_TOKEN`.
   - Opcional: define `DEV_GUILD_ID` con el ID de tu servidor para que los comandos se sincronicen al instante.

3. **Ejecuta el bot**
   - **Windows**: `iniciar.bat`
   - **Linux / macOS**: `chmod +x iniciar.sh && ./iniciar.sh`

   La primera ejecución crea el entorno virtual `.venv` e instala las dependencias automáticamente.

4. **Actualizar dependencias** *(útil cuando YouTube cambia algo y `/play` falla)*
   - **Windows**: `actualizar.bat`
   - **Linux / macOS**: `./iniciar.sh actualizar`

## Agregar nuevos módulos

Los módulos viven en `bot/cogs/` y se cargan solos al iniciar (salvo archivos que empiecen con `_`).

1. Copia `bot/cogs/_plantilla.py` como `bot/cogs/mi_modulo.py`.
2. Edita la clase y agrega tus comandos (en la plantilla están los comentarios de uso).
3. Reinicia el bot, o usa `/recargar mi_modulo` seguido de `/sincronizar`.

## Notas rápidas

- Si `/play` sigue fallando tras actualizar `yt-dlp`, instala [Deno](https://deno.com/) (`winget install DenoLand.Deno`), que `yt-dlp` usa para resolver YouTube.
- Los logs se guardan en `logs/bot.log`.
