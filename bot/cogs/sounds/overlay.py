"""Audio que pone un sonido "encima" de lo que esté sonando.

discord.py solo reproduce un audio a la vez por conexión. Para que un sonido interrumpa la música
sin perderla, la fuente que suena pasa a ser un SoundOverlay que envuelve la música (`base`):
mientras haya un sonido, entrega el sonido y la música queda congelada en su sitio; cuando el
sonido termina, sigue entregando la música desde donde iba.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Callable

import discord
from discord.opus import Encoder as OpusEncoder

from bot.core.errors import UserFacingError

MAX_SOUND_SECONDS = 10

SILENCE = b"\x00" * OpusEncoder.FRAME_SIZE


class PrimedSource(discord.AudioSource):
    """Lee el primer fragmento por adelantado, para que FFmpeg ya esté listo cuando el audio cambie.

    Sin esto, el hilo de audio se quedaría esperando a que arranque FFmpeg y luego mandaría
    varios fragmentos de golpe para recuperar el tiempo perdido.
    """

    def __init__(self, inner: discord.AudioSource, first: bytes) -> None:
        self.inner = inner
        self._first: bytes | None = first

    def read(self) -> bytes:
        if self._first is not None:
            data, self._first = self._first, None
            return data
        return self.inner.read()

    def cleanup(self) -> None:
        self.inner.cleanup()


async def open_sound(path: Path, ffmpeg_path: str, volume: float = 1.0) -> PrimedSource:
    """Abre un sonido ya procesado por la biblioteca (el recorte aquí es solo por si acaso)."""
    ffmpeg = discord.FFmpegPCMAudio(
        str(path),
        executable=ffmpeg_path,
        before_options="-nostdin",
        options=f"-vn -t {MAX_SOUND_SECONDS} -loglevel error",
    )
    source = discord.PCMVolumeTransformer(ffmpeg, volume=volume)
    first = await asyncio.to_thread(source.read)
    if not first:
        source.cleanup()
        raise UserFacingError(f"No pude leer el archivo `{path.name}`.")
    return PrimedSource(source, first)


class SoundOverlay(discord.AudioSource):
    """Reproduce un sonido y, al terminar, continúa con `base` (la música), si la hay.

    `read` corre en el hilo de audio de discord.py y `play` en el event loop: el lock evita
    que se cambie el sonido justo mientras se está leyendo.
    """

    def __init__(self, base: discord.AudioSource | None, on_sound_end: Callable[[], None]) -> None:
        self.base = base
        # La música estaba en pausa: al terminar el sonido hay que volver a pausarla, no retomarla.
        self.hold_base = False
        self._on_sound_end = on_sound_end  # se llama desde el hilo de audio
        self._sound: discord.AudioSource | None = None
        self._ended = False
        self._lock = threading.Lock()

    @property
    def has_sound(self) -> bool:
        return self._sound is not None

    def play(self, sound: discord.AudioSource) -> bool:
        """Pone un sonido nuevo, cortando el anterior. False si este audio ya terminó."""
        with self._lock:
            if self._ended:
                return False
            old, self._sound = self._sound, sound
        if old:
            old.cleanup()
        return True

    def read(self) -> bytes:
        finished = None
        with self._lock:
            if self._sound is not None:
                data = self._sound.read()
                if data:
                    return data
                finished, self._sound = self._sound, None
            if self.base is None:
                self._ended = True
        if finished:
            finished.cleanup()
            self._on_sound_end()

        if self.base is None:
            return b""
        if self.hold_base:
            # Silencio hasta que el bot vuelva a pausar (lo hace on_sound_end en el event loop).
            return SILENCE
        return self.base.read()

    def cleanup(self) -> None:
        with self._lock:
            self._ended = True
            sound, self._sound = self._sound, None
        if sound:
            sound.cleanup()
        if self.base:
            self.base.cleanup()
