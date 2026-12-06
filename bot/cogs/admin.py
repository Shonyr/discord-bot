"""Comandos de mantenimiento, solo para el dueño del bot."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.bot import Bot
from bot.core.errors import UserFacingError


async def is_owner(interaction: discord.Interaction) -> bool:
    # El dueño es quien creó la aplicación en el Developer Portal.
    return await interaction.client.is_owner(interaction.user)  # type: ignore[attr-defined]


class Admin(commands.Cog, name="Admin"):
    """Mantenimiento del bot (solo el dueño)."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def module_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        names = [ext.rsplit(".", 1)[-1] for ext in Bot.discover_extensions()]
        return [app_commands.Choice(name=n, value=n) for n in names if current.lower() in n.lower()][:25]

    @app_commands.command(name="recargar", description="Recarga un módulo sin reiniciar el bot")
    @app_commands.describe(modulo="Nombre del módulo, por ejemplo: general o music")
    @app_commands.autocomplete(modulo=module_autocomplete)
    @app_commands.check(is_owner)
    async def reload(self, interaction: discord.Interaction, modulo: str) -> None:
        extension = f"bot.cogs.{modulo}"
        try:
            if extension in self.bot.extensions:
                await self.bot.reload_extension(extension)
            else:
                await self.bot.load_extension(extension)
        except commands.ExtensionError as e:
            raise UserFacingError(f"No se pudo recargar `{modulo}`: {e}") from e
        await interaction.response.send_message(
            f"🔄 Módulo `{modulo}` recargado. Si agregaste o cambiaste comandos, usa `/sincronizar`.",
            ephemeral=True,
        )

    @app_commands.command(name="sincronizar", description="Vuelve a registrar los slash commands en Discord")
    @app_commands.check(is_owner)
    async def sync(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        count = await self.bot.sync_commands()
        await interaction.followup.send(f"✅ {count} comandos sincronizados.", ephemeral=True)

    @app_commands.command(name="modulos", description="Lista los módulos cargados")
    @app_commands.check(is_owner)
    async def modules(self, interaction: discord.Interaction) -> None:
        loaded = sorted(ext.rsplit(".", 1)[-1] for ext in self.bot.extensions)
        await interaction.response.send_message("📦 " + ", ".join(f"`{n}`" for n in loaded), ephemeral=True)


async def setup(bot: Bot) -> None:
    await bot.add_cog(Admin(bot))
