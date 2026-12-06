"""Plantilla para crear un módulo nuevo.

1. Copia este archivo dentro de bot/cogs/ con un nombre SIN '_' al inicio (ej: saludos.py).
2. Cambia el nombre de la clase y agrega tus comandos.
3. Reinicia el bot (o usa /recargar + /sincronizar).

Si el módulo crece, conviértelo en carpeta como bot/cogs/music/.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.bot import Bot
from bot.core.errors import UserFacingError


class Plantilla(commands.Cog, name="Plantilla"):
    """Descripción corta del módulo (aparece en /ayuda)."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    @app_commands.command(name="hola", description="Te saluda")
    @app_commands.describe(nombre="A quién saludar")
    async def hola(self, interaction: discord.Interaction, nombre: str | None = None) -> None:
        if nombre == "error":
            # Así se le muestra un error al usuario; el bot responde solo.
            raise UserFacingError("Ese nombre no me gusta.")
        await interaction.response.send_message(f"👋 ¡Hola, {nombre or interaction.user.mention}!")

    # Ejemplo de evento: reaccionar cuando alguien entra al servidor
    # (requiere activar el intent `members` en el bot y en el Developer Portal).
    # @commands.Cog.listener()
    # async def on_member_join(self, member: discord.Member) -> None:
    #     ...


async def setup(bot: Bot) -> None:
    await bot.add_cog(Plantilla(bot))
