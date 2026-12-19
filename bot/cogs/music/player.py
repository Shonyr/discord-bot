"""Reproductor por servidor: cola, repetición, volumen y avance automático de canciones."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from enum import Enum
from typing import Callable

import discord

from bot.utils.volume import get_volume

from .embeds import now_playing_embed
from .source import Track, resolve_stream

log = logging.getLogger(__name__)

IDLE_TIMEOUT = 300  # segundos sin nada en la cola antes de desconectarse

FFMPEG_BEFORE_OPTIONS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"
FFMPEG_OPTIONS = "-vn"


class LoopMode(Enum):
    OFF = "off"
    TRACK = "track"
    QUEUE = "queue"


class GuildPlayer:
    """Uno por servidor. Una tarea en segundo plano va sacando canciones de la cola y las reproduce."""

    def __init__(
        self,
        guild: discord.Guild,
        text_channel: discord.abc.Messageable,
        ffmpeg_path: str,
        on_close: Callable[[GuildPlayer], None],
    ) -> None:
        self.guild = guild
        self.text_channel = text_channel
        self.ffmpeg_path = ffmpeg_path
        self._on_close = on_close

        self.queue: deque[Track] = deque()
        self.current: Track | None = None
        self.loop_mode = LoopMode.OFF
        # Referencia propia al audio de la canción: un sonido (/sonidos) puede envolverlo,
        # así que `vc.source` no siempre es este objeto.
        self._source: discord.PCMVolumeTransformer | None = None

        self._wakeup = asyncio.Event()  # hay canciones nuevas en la cola
        self._track_done = asyncio.Event()  # terminó la canción actual
        self._skip_requested = False
        self._closed = False
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._player_loop(), name=f"music-player-{guild.id}")

    # ---- Estado ---------------------------------------------------------------

    @property
    def voice_client(self) -> discord.VoiceClient | None:
        return self.guild.voice_client  # type: ignore[return-value]

    @property
    def is_paused(self) -> bool:
        vc = self.voice_client
        return bool(vc and vc.is_paused())

    @property
    def is_busy(self) -> bool:
        return self.current is not None or bool(self.queue)

    # ---- Controles ------------------------------------------------------------

    def enqueue(self, tracks: list[Track]) -> None:
        self.queue.extend(tracks)
        self._wakeup.set()

    def skip(self) -> None:
        vc = self.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            self._skip_requested = True
            vc.stop()  # dispara el callback `after`, que avanza a la siguiente

    def pause(self) -> bool:
        vc = self.voice_client
        if vc and vc.is_playing():
            vc.pause()
            return True
        return False

    def resume(self) -> bool:
        vc = self.voice_client
        if vc and vc.is_paused():
            vc.resume()
            return True
        return False

    def stop(self) -> None:
        """Vacía la cola y corta la canción actual, pero se queda en el canal."""
        self.queue.clear()
        self.loop_mode = LoopMode.OFF
        self.skip()

    def apply_volume(self, volume: float) -> None:
        """Aplica al instante un cambio del volumen general a la canción que está sonando."""
        if self._source:
            self._source.volume = volume

    async def close(self) -> None:
        """Detiene todo, sale del canal de voz y libera el reproductor."""
        if self._closed:
            return
        self._closed = True
        self.queue.clear()
        if self._task is not asyncio.current_task():
            self._task.cancel()
        vc = self.voice_client
        if vc:
            await vc.disconnect(force=True)
        self._on_close(self)

    async def send(self, content: str | None = None, *, embed: discord.Embed | None = None) -> None:
        try:
            await self.text_channel.send(content, embed=embed)
        except discord.HTTPException:
            log.warning("No se pudo enviar un mensaje al canal de texto de %s", self.guild.id)

    # ---- Bucle de reproducción ------------------------------------------------

    async def _next_track(self) -> Track:
        while not self.queue:
            self._wakeup.clear()
            await self._wakeup.wait()
        return self.queue.popleft()

    async def _player_loop(self) -> None:
        try:
            while True:
                try:
                    track = await asyncio.wait_for(self._next_track(), timeout=IDLE_TIMEOUT)
                except asyncio.TimeoutError:
                    await self.send("💤 Me desconecto por inactividad.")
                    break

                vc = self.voice_client
                if vc is None or not vc.is_connected():
                    break
                await self._play(vc, track)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Error en el reproductor de %s", self.guild.id)
        await self.close()

    async def _play(self, vc: discord.VoiceClient, track: Track) -> None:
        try:
            stream_url = await resolve_stream(track)
        except Exception as e:
            log.warning("No se pudo resolver %s: %s", track.url, e)
            await self.send(f"⚠️ No pude reproducir **{track.title}**, la salto. ({e})")
            return

        source = discord.PCMVolumeTransformer(
            discord.FFmpegPCMAudio(
                stream_url,
                executable=self.ffmpeg_path,
                before_options=FFMPEG_BEFORE_OPTIONS,
                options=FFMPEG_OPTIONS,
            ),
            volume=get_volume(self.guild.id),
        )

        # Si está sonando un sonido (/sonidos) con el bot sin música, se espera a que termine.
        while vc.is_playing() and vc.is_connected():
            await asyncio.sleep(0.1)
        if vc.is_paused():
            vc.stop()
        if not vc.is_connected():
            source.cleanup()
            return

        self.current = track
        self._source = source
        self._skip_requested = False
        self._track_done.clear()
        vc.play(source, after=self._after_track)
        await self.send(embed=now_playing_embed(track, self))

        await self._track_done.wait()
        self.current = None
        self._source = None

        if self.loop_mode is LoopMode.TRACK and not self._skip_requested:
            self.queue.appendleft(track)
        elif self.loop_mode is LoopMode.QUEUE:
            self.queue.append(track)

    def _after_track(self, error: Exception | None) -> None:
        # discord.py llama esto desde otro hilo: hay que volver al event loop de forma segura.
        if error:
            log.error("Error de reproducción en %s: %s", self.guild.id, error)
        self._loop.call_soon_threadsafe(self._track_done.set)
