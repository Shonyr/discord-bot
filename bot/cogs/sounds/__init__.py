"""Módulo de sonidos: audios cortos de la carpeta sounds/ que el bot reproduce en tu canal de voz."""

from bot.core.bot import Bot

from .cog import Sounds


async def setup(bot: Bot) -> None:
    await bot.add_cog(Sounds(bot))
