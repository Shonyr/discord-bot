"""Comandos generales y de diversión."""

from __future__ import annotations

import random

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.bot import Bot
from bot.utils.formatting import COLOR

EIGHT_BALL_ANSWERS = [
    "Sí, definitivamente.",
    "Es cierto.",
    "Sin duda.",
    "Puedes contar con ello.",
    "Como yo lo veo, sí.",
    "Lo más probable.",
    "Las señales apuntan a que sí.",
    "Respuesta confusa, intenta otra vez.",
    "Pregunta de nuevo más tarde.",
    "Mejor no te lo digo ahora.",
    "No puedo predecirlo ahora.",
    "No cuentes con ello.",
    "Mi respuesta es no.",
    "Mis fuentes dicen que no.",
    "Muy dudoso.",
]


class General(commands.Cog, name="General"):
    """Comandos básicos y de diversión."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    @app_commands.command(name="ping", description="Muestra la latencia del bot")
    async def ping(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(f"🏓 Pong! {self.bot.latency * 1000:.0f} ms")

    @app_commands.command(name="8ball", description="Hazle una pregunta a la bola mágica")
    @app_commands.describe(pregunta="Lo que quieres saber")
    async def eight_ball(self, interaction: discord.Interaction, pregunta: str) -> None:
        embed = discord.Embed(color=COLOR)
        embed.add_field(name="❓ Pregunta", value=pregunta, inline=False)
        embed.add_field(name="🎱 Respuesta", value=random.choice(EIGHT_BALL_ANSWERS), inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="dado", description="Lanza uno o varios dados")
    @app_commands.describe(caras="Caras de cada dado (por defecto 6)", cantidad="Cuántos dados (por defecto 1)")
    async def dice(
        self,
        interaction: discord.Interaction,
        caras: app_commands.Range[int, 2, 1000] = 6,
        cantidad: app_commands.Range[int, 1, 20] = 1,
    ) -> None:
        rolls = [random.randint(1, caras) for _ in range(cantidad)]
        detail = f" ({' + '.join(map(str, rolls))})" if cantidad > 1 else ""
        await interaction.response.send_message(f"🎲 {cantidad}d{caras}: **{sum(rolls)}**{detail}")

    @app_commands.command(name="moneda", description="Lanza una moneda")
    async def coin(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(f"🪙 ¡{random.choice(['Cara', 'Sello'])}!")

    @app_commands.command(name="ayuda", description="Lista todos los comandos del bot")
    async def help(self, interaction: discord.Interaction) -> None:
        # Se genera sola a partir de los módulos cargados: los comandos nuevos aparecen sin tocar esto.
        is_owner = await self.bot.is_owner(interaction.user)
        embed = discord.Embed(title="📖 Comandos", color=COLOR)
        for cog in self.bot.cogs.values():
            if cog.qualified_name == "Admin" and not is_owner:
                continue
            lines = [
                f"`/{cmd.qualified_name}` — {cmd.description}"
                for cmd in cog.walk_app_commands()
                if isinstance(cmd, app_commands.Command)
            ]
            if lines:
                embed.add_field(name=cog.qualified_name, value="\n".join(lines)[:1024], inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: Bot) -> None:
    await bot.add_cog(General(bot))
