"""Búsqueda de canciones y obtención del audio con yt-dlp."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

import discord
import yt_dlp

from bot.core.errors import UserFacingError

URL_RE = re.compile(r"^https?://", re.IGNORECASE)
MAX_PLAYLIST_TRACKS = 100

_COMMON_OPTS: dict[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "noplaylist": True,  # un enlace watch?v=...&list=... reproduce solo ese video
    "source_address": "0.0.0.0",
}

# Búsqueda rápida: para playlists solo trae títulos y enlaces, sin resolver cada video.
SEARCH_OPTS = {**_COMMON_OPTS, "extract_flat": "in_playlist", "playlistend": MAX_PLAYLIST_TRACKS}

# Resolución completa justo antes de reproducir (los enlaces de audio caducan en unas horas).
STREAM_OPTS = {**_COMMON_OPTS, "format": "bestaudio/best"}


@dataclass
class Track:
    title: str
    url: str  # enlace de la página (YouTube, SoundCloud…), no el del audio
    duration: int | None
    requester: discord.abc.User
    thumbnail: str | None = None

    @classmethod
    def from_info(cls, info: dict[str, Any], requester: discord.abc.User) -> Track:
        thumbnail = info.get("thumbnail")
        if not thumbnail and info.get("thumbnails"):
            thumbnail = info["thumbnails"][-1].get("url")
        duration = info.get("duration")
        return cls(
            title=info.get("title") or "Sin título",
            url=info.get("webpage_url") or info["url"],
            duration=int(duration) if duration else None,
            requester=requester,
            thumbnail=thumbnail,
        )


def _extract(query: str, opts: dict[str, Any]) -> dict[str, Any]:
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(query, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise UserFacingError(f"No pude obtener eso: {_clean_error(e)}") from e
    if info is None:
        raise UserFacingError("No encontré nada.")
    return info


def _clean_error(error: Exception) -> str:
    return str(error).removeprefix("ERROR: ").split("\n", 1)[0][:200]


async def search_tracks(query: str, requester: discord.abc.User) -> list[Track]:
    """Acepta un texto de búsqueda, un enlace a un video o un enlace a una playlist."""
    query = query.strip()
    if not URL_RE.match(query):
        query = f"ytsearch1:{query}"

    # yt-dlp es bloqueante: se ejecuta en otro hilo para no congelar el bot.
    info = await asyncio.to_thread(_extract, query, SEARCH_OPTS)

    entries = info.get("entries") if "entries" in info else [info]
    tracks = [Track.from_info(e, requester) for e in entries or [] if e and (e.get("webpage_url") or e.get("url"))]
    if not tracks:
        raise UserFacingError("No encontré resultados para esa búsqueda.")
    return tracks


async def resolve_stream(track: Track) -> str:
    """Devuelve el enlace directo al audio de la canción, listo para FFmpeg."""
    info = await asyncio.to_thread(_extract, track.url, STREAM_OPTS)
    # Completa los datos que la búsqueda rápida pudo no traer.
    if track.duration is None and info.get("duration"):
        track.duration = int(info["duration"])
    track.thumbnail = track.thumbnail or info.get("thumbnail")
    return info["url"]
