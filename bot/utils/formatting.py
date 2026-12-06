"""Utilidades de formato compartidas por todos los módulos."""

import discord

COLOR = discord.Color.blurple()


def format_duration(seconds: float | None) -> str:
    """125 -> '2:05', 3725 -> '1:02:05', None -> 'en vivo'."""
    if seconds is None:
        return "en vivo"
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02}:{secs:02}"
    return f"{minutes}:{secs:02}"


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
