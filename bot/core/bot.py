"""Clase principal del bot: carga los módulos (cogs), sincroniza comandos y maneja errores."""

from __future__ import annotations

import logging
import pkgutil

import discord
from discord import app_commands
from discord.ext import commands

from bot import cogs
from bot.config import Settings
from bot.core.errors import UserFacingError

log = logging.getLogger(__name__)


class Bot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        # Los intents por defecto incluyen `guilds` y `voice_states`, que es lo necesario
        # para slash commands y para saber en qué canal de voz está cada usuario.
        intents = discord.Intents.default()
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.settings = settings
        self.tree.on_error = self.on_app_command_error

    # ---- Arranque -------------------------------------------------------------

    async def setup_hook(self) -> None:
        for extension in self.discover_extensions():
            try:
                await self.load_extension(extension)
                log.info("Módulo cargado: %s", extension)
            except Exception:
                log.exception("No se pudo cargar el módulo %s", extension)

        await self.sync_commands()

    @staticmethod
    def discover_extensions() -> list[str]:
        """Todos los módulos dentro de bot/cogs, salvo los que empiezan con '_'."""
        return [
            f"{cogs.__name__}.{module.name}"
            for module in pkgutil.iter_modules(cogs.__path__)
            if not module.name.startswith("_")
        ]

    async def sync_commands(self) -> int:
        """Registra los slash commands en Discord.

        Con DEV_GUILD_ID se registran solo en ese servidor (aparecen al instante);
        sin él se registran globalmente (puede tardar en verse).
        """
        if self.settings.dev_guild_id:
            guild = discord.Object(id=self.settings.dev_guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("%d comandos sincronizados en el servidor %s", len(synced), guild.id)
        else:
            synced = await self.tree.sync()
            log.info("%d comandos sincronizados globalmente", len(synced))
        return len(synced)

    async def on_ready(self) -> None:
        assert self.user is not None
        log.info("Conectado como %s (id %s) en %d servidor(es)", self.user, self.user.id, len(self.guilds))

    # ---- Errores --------------------------------------------------------------

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.CommandInvokeError) and isinstance(error.original, UserFacingError):
            error = error.original

        if isinstance(error, UserFacingError):
            message = f"⚠️ {error}"
        elif isinstance(error, app_commands.CommandOnCooldown):
            message = f"⏳ Espera {error.retry_after:.1f}s antes de volver a usar este comando."
        elif isinstance(error, app_commands.CheckFailure):
            message = "🚫 No puedes usar este comando."
        else:
            command = interaction.command.qualified_name if interaction.command else "?"
            log.error("Error en /%s", command, exc_info=error)
            message = "💥 Ocurrió un error inesperado. Revisa los logs del bot."

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            log.warning("No se pudo enviar el mensaje de error al usuario")
