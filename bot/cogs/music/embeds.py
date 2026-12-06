"""Mensajes visuales del módulo de música."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from bot.utils.formatting import COLOR, format_duration, truncate

from .source import Track

if TYPE_CHECKING:
    from .player import GuildPlayer

LOOP_LABELS = {"off": "Desactivada", "track": "🔂 Canción", "queue": "🔁 Cola"}
QUEUE_PAGE_SIZE = 10


def now_playing_embed(track: Track, player: GuildPlayer) -> discord.Embed:
    embed = discord.Embed(
        title="🎶 Reproduciendo",
        description=f"**[{truncate(track.title, 200)}]({track.url})**",
        color=COLOR,
    )
    embed.add_field(name="Duración", value=format_duration(track.duration))
    embed.add_field(name="Pedida por", value=track.requester.mention)
    embed.add_field(name="Repetición", value=LOOP_LABELS[player.loop_mode.value])
    if player.queue:
        embed.set_footer(text=f"{len(player.queue)} en cola · siguiente: {truncate(player.queue[0].title, 80)}")
    if track.thumbnail:
        embed.set_thumbnail(url=track.thumbnail)
    return embed


def queue_embed(player: GuildPlayer, page: int) -> discord.Embed:
    tracks = list(player.queue)
    pages = max(1, -(-len(tracks) // QUEUE_PAGE_SIZE))
    page = min(max(page, 1), pages)
    start = (page - 1) * QUEUE_PAGE_SIZE

    embed = discord.Embed(title="📜 Cola de reproducción", color=COLOR)

    if player.current:
        status = "⏸️" if player.is_paused else "▶️"
        embed.add_field(
            name="Sonando ahora",
            value=f"{status} [{truncate(player.current.title, 80)}]({player.current.url}) "
            f"`{format_duration(player.current.duration)}`",
            inline=False,
        )

    if tracks:
        lines = [
            f"`{i}.` [{truncate(t.title, 60)}]({t.url}) `{format_duration(t.duration)}` · {t.requester.display_name}"
            for i, t in enumerate(tracks[start : start + QUEUE_PAGE_SIZE], start=start + 1)
        ]
        embed.add_field(name="Siguientes", value="\n".join(lines)[:1024], inline=False)
    else:
        embed.add_field(name="Siguientes", value="La cola está vacía.", inline=False)

    total = sum(t.duration or 0 for t in tracks)
    embed.set_footer(
        text=f"Página {page}/{pages} · {len(tracks)} canciones · {format_duration(total)} en total · "
        f"Repetición: {LOOP_LABELS[player.loop_mode.value]}"
    )
    return embed
