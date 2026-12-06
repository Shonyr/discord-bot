"""Módulo de música: reproduce audio de YouTube, SoundCloud y otros sitios soportados por yt-dlp."""

from bot.core.bot import Bot

from .cog import Music


async def setup(bot: Bot) -> None:
    await bot.add_cog(Music(bot))
