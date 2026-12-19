# Bot de Discord personal

Bot modular en Python hecho con [discord.py](https://discordpy.readthedocs.io/), pensado como base ligera para un servidor entre amigos y fácil de ampliar con nuevos módulos (*cogs*).

## Funcionalidades

- **General**: `/ping`, `/8ball`, `/dado`, `/moneda`, `/ayuda` (generado automáticamente).
- **Música**: reproductor por servidor con `yt-dlp` y `FFmpeg` (`/play` con búsqueda, enlaces y playlists, `/pausa`, `/continuar`, `/saltar`, `/detener`, `/sonando`, `/cola`, `/quitar`, `/mover`, `/aleatorio`, `/limpiar`, `/repetir`, `/volumen` (general: música y sonidos), `/unirse`, `/salir`). Se desconecta solo tras 5 min de inactividad o 30 s solo en el canal.
- **Sonidos**: `/sonidos <nombre>` hace que el bot entre a tu canal, reproduzca el sonido y se vaya; sin nombre, lista los disponibles. Si hay música, se pausa mientras suena el sonido y luego sigue. Un sonido nuevo corta al anterior. El volumen se maneja con `/volumen`, que es general (música y sonidos), se guarda por servidor y por defecto está al 50 %, el nivel con el que música y sonidos quedan nivelados. Se agregan con `/sonido-subir` (audio o video de hasta 60 s), con `/sonido-subir-yt` (enlace de YouTube, TikTok, X, SoundCloud…; solo se descargan los 10 s que se usan) o dejando archivos en la carpeta `sounds/`, y se quitan con `/sonido-borrar`. Ambos comandos de subida aceptan `inicio` (ej. `1:23`) para elegir desde qué momento tomar el sonido; en los enlaces con `?t=` se usa ese tiempo.
- **Admin** *(solo el dueño del bot)*: `/recargar` (recarga módulos en caliente), `/sincronizar` y `/modulos`.

## Requisitos

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) en el `PATH` *(para música y sonidos; en Windows: `winget install Gyan.FFmpeg`)*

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
- **Carpeta de sonidos** (`sounds/`, no se sube a git):
  - Puedes dejar archivos a mano (mp3, ogg, wav, m4a, mp4…); el nombre del archivo es el nombre del sonido (`Sad Violin.mp3` → `sad-violin`).
  - Cada sonido se procesa una sola vez al entrar (al subirlo, al arrancar el bot o al usarlo por primera vez): se recorta a 10 s, se corrige el volumen solo si es extremo y se guarda como `<nombre>.ogg`. **El archivo original se reemplaza**.
  - `sounds/catalogo.json` registra cada sonido procesado (duración, volumen original, ajuste aplicado, quién lo subió y cuándo). Si lo borras, se reconstruye solo.
  - Los límites de volumen están en `bot/cogs/sounds/library.py` (`QUIET_FLOOR_LUFS` y `LOUD_CAP_LUFS`); cambiarlos solo afecta a los sonidos que se procesen después.
