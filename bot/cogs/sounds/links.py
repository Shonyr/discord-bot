"""Descarga de sonidos desde enlaces (YouTube, TikTok, X, SoundCloud… lo que soporte yt-dlp).

Está aislado a propósito: yt-dlp se importa recién al usarlo y cualquier fallo suyo se convierte en un
mensaje para el usuario. Si YouTube cambia algo y esto deja de funcionar, el resto de los sonidos
(subir archivos, la carpeta, reproducir) sigue igual.

yt-dlp solo se usa para conseguir el enlace directo al audio; luego FFmpeg salta al momento pedido y
lee únicamente esos segundos, así que da igual que el video dure 30 segundos o 3 horas.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bot.core.errors import UserFacingError

from .library import run_ffmpeg
from .overlay import MAX_SOUND_SECONDS

log = logging.getLogger(__name__)

URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
EXTRACT_TIMEOUT = 30
_TIME_RE = re.compile(r"^(?:(\d+):)?(?:(\d+):)?(\d+(?:[.,]\d+)?)$")


@dataclass
class LinkAudio:
    path: Path  # tramo ya cortado, listo para pasarlo a la biblioteca
    title: str
    start: float


def parse_time(text: str) -> float:
    """'83' -> 83, '1:23' -> 83, '1:02:03' -> 3723."""
    match = _TIME_RE.match(text.strip())
    if not match:
        raise UserFacingError(f"No entiendo el tiempo `{text}`. Usa segundos (`83`) o minutos:segundos (`1:23`).")
    first, second, seconds = match.groups()
    parts = [int(p) for p in (first, second) if p is not None]
    total = float(seconds.replace(",", "."))
    for i, value in enumerate(reversed(parts)):
        total += value * 60 ** (i + 1)
    return total


def format_time(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}:{secs:02}"


async def download_clip(url: str, start: float | None, directory: Path, ffmpeg_path: str) -> LinkAudio:
    """Baja los MAX_SOUND_SECONDS que se van a usar, desde `start`.

    Si no se indica `start`, se usa el tiempo que traiga el enlace (`?t=83`), o el principio.
    """
    url = url.strip()
    if not URL_RE.match(url):
        raise UserFacingError("Eso no parece un enlace (debe empezar con http:// o https://).")
    try:
        info = await asyncio.wait_for(asyncio.to_thread(_extract, url), timeout=EXTRACT_TIMEOUT)
    except asyncio.TimeoutError as e:
        raise UserFacingError("El enlace tardó demasiado en responder.") from e

    clip_start = start if start is not None else float(info.get("start_time") or 0)
    duration = info.get("duration")
    if duration and clip_start >= duration:
        raise UserFacingError(
            f"El inicio ({format_time(clip_start)}) es posterior al final del video ({format_time(duration)})."
        )

    directory.mkdir(exist_ok=True)
    dest = directory / f".link-{uuid.uuid4().hex}.wav"
    headers = "".join(f"{k}: {v}\r\n" for k, v in (info.get("http_headers") or {}).items())
    args = [
        "-y",
        "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
        *(["-headers", headers] if headers else []),
        *(["-ss", f"{clip_start:.2f}"] if clip_start else []),
        "-i", info["url"],
        "-vn", "-t", str(MAX_SOUND_SECONDS), "-ac", "2", "-ar", "48000",
        str(dest),
    ]  # fmt: skip
    try:
        returncode, output = await run_ffmpeg(ffmpeg_path, *args)
        if returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            log.warning("FFmpeg no pudo bajar el tramo de %s: %s", url, output[-500:])
            raise UserFacingError("No pude descargar el audio de ese enlace.")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return LinkAudio(path=dest, title=info.get("title") or "sin título", start=clip_start)


class _QuietLogger:
    """yt-dlp escribe en consola aunque se le pida silencio; así todo va al log del bot, en DEBUG."""

    def debug(self, msg: str) -> None:
        log.debug("yt-dlp: %s", msg)

    info = warning = error = debug


def _extract(url: str) -> dict[str, Any]:
    try:
        import yt_dlp
    except Exception as e:  # yt-dlp no instalado o roto
        log.exception("No se pudo cargar yt-dlp")
        raise UserFacingError("La descarga desde enlaces no está disponible ahora mismo.") from e

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "extract_flat": "in_playlist",  # una playlist se rechaza al instante, sin leer cada video
        "socket_timeout": 15,
        "format": "bestaudio/best",
        "logger": _QuietLogger(),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        message = str(e).removeprefix("ERROR: ").split("\n", 1)[0][:200]
        raise UserFacingError(f"No pude obtener ese enlace: {message}") from e
    except Exception as e:
        log.exception("Error inesperado leyendo %s", url)
        raise UserFacingError("No pude obtener el audio de ese enlace.") from e

    if not info or info.get("_type") == "playlist" or info.get("entries"):
        raise UserFacingError("Ese enlace no es un solo video o audio.")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise UserFacingError("No se pueden guardar sonidos de un directo.")
    if not info.get("url"):
        raise UserFacingError("No encontré un audio que pueda descargar en ese enlace.")
    return info
