"""Comandos de música."""

from __future__ import annotations

import asyncio
import logging
import random

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.bot import Bot
from bot.core.errors import UserFacingError
from bot.utils.formatting import truncate
from bot.utils.volume import DEFAULT_VOLUME, MAX_VOLUME, get_volume, set_volume

from .embeds import now_playing_embed, queue_embed
from .player import GuildPlayer, LoopMode
from .source import search_tracks

log = logging.getLogger(__name__)

ALONE_TIMEOUT = 30  # segundos solo en el canal antes de irse


class Music(commands.Cog, name="Música"):
    """Reproduce música en tu canal de voz."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.players: dict[int, GuildPlayer] = {}
        self._alone_tasks: dict[int, asyncio.Task[None]] = {}

    async def cog_unload(self) -> None:
        for task in self._alone_tasks.values():
            task.cancel()
        self._alone_tasks.clear()
        # Al recargar el módulo se cierran los reproductores para no dejar nada colgado.
        for player in list(self.players.values()):
            await player.close()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise UserFacingError("Los comandos de música solo funcionan dentro de un servidor.")
        return True

    # ---- Helpers --------------------------------------------------------------

    def _on_player_close(self, player: GuildPlayer) -> None:
        self._cancel_alone_timer(player.guild.id)
        if self.players.get(player.guild.id) is player:
            del self.players[player.guild.id]

    def _cancel_alone_timer(self, guild_id: int) -> None:
        task = self._alone_tasks.pop(guild_id, None)
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()

    def _schedule_alone_timer(self, guild: discord.Guild) -> None:
        self._cancel_alone_timer(guild.id)
        self._alone_tasks[guild.id] = asyncio.create_task(self._leave_if_still_alone(guild))

    def _get_or_create_player(self, interaction: discord.Interaction) -> GuildPlayer:
        assert interaction.guild is not None
        player = self.players.get(interaction.guild.id)
        if player is None:
            player = GuildPlayer(
                guild=interaction.guild,
                text_channel=interaction.channel,  # type: ignore[arg-type]
                ffmpeg_path=self.bot.settings.ffmpeg_path,
                on_close=self._on_player_close,
            )
            self.players[interaction.guild.id] = player
        return player

    def _user_voice_channel(self, interaction: discord.Interaction) -> discord.VoiceChannel | discord.StageChannel:
        """Canal de voz del usuario, verificando que el bot pueda entrar y hablar."""
        member = interaction.user
        assert isinstance(member, discord.Member)
        if member.voice is None or member.voice.channel is None:
            raise UserFacingError("Tienes que estar en un canal de voz.")

        channel = member.voice.channel
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.connect and perms.speak):
            raise UserFacingError(f"No tengo permisos para entrar o hablar en {channel.mention}.")

        vc = channel.guild.voice_client
        player = self.players.get(channel.guild.id)
        if vc and vc.channel != channel and player and player.is_busy:
            raise UserFacingError(f"Estoy ocupado reproduciendo en {vc.channel.mention}.")  # type: ignore[union-attr]
        return channel

    async def _connect(self, channel: discord.VoiceChannel | discord.StageChannel) -> discord.VoiceClient:
        vc = channel.guild.voice_client
        try:
            if vc is None:
                return await channel.connect(timeout=15, self_deaf=True)
            if vc.channel != channel:
                await vc.move_to(channel)  # type: ignore[attr-defined]
        except asyncio.TimeoutError as e:
            raise UserFacingError("No pude conectarme al canal de voz (tiempo agotado).") from e
        return vc  # type: ignore[return-value]

    def _controlling_player(self, interaction: discord.Interaction) -> GuildPlayer:
        """Reproductor del servidor, exigiendo que el usuario esté en el mismo canal que el bot."""
        assert interaction.guild is not None
        player = self.players.get(interaction.guild.id)
        vc = interaction.guild.voice_client
        if player is None or vc is None:
            raise UserFacingError("No estoy en ningún canal de voz.")
        member = interaction.user
        assert isinstance(member, discord.Member)
        if member.voice is None or member.voice.channel != vc.channel:
            raise UserFacingError(f"Tienes que estar en {vc.channel.mention} para controlar la música.")  # type: ignore[union-attr]
        return player

    # ---- Conexión -------------------------------------------------------------

    @app_commands.command(name="unirse", description="El bot entra a tu canal de voz")
    async def join(self, interaction: discord.Interaction) -> None:
        channel = self._user_voice_channel(interaction)
        await interaction.response.defer()
        await self._connect(channel)
        self._get_or_create_player(interaction)
        await interaction.followup.send(f"🔊 Conectado a {channel.mention}")

    @app_commands.command(name="salir", description="El bot sale del canal de voz y vacía la cola")
    async def leave(self, interaction: discord.Interaction) -> None:
        player = self._controlling_player(interaction)
        await player.close()
        await interaction.response.send_message("👋 ¡Nos vemos!")

    # ---- Reproducción ---------------------------------------------------------

    @app_commands.command(name="play", description="Reproduce una canción o la agrega a la cola")
    @app_commands.describe(busqueda="Nombre de la canción, o enlace a un video o playlist")
    async def play(self, interaction: discord.Interaction, busqueda: str) -> None:
        channel = self._user_voice_channel(interaction)
        await interaction.response.defer()  # buscar y conectar tarda más de los 3 s que da Discord

        tracks = await search_tracks(busqueda, interaction.user)
        await self._connect(channel)
        player = self._get_or_create_player(interaction)
        was_busy = player.is_busy
        player.enqueue(tracks)

        if len(tracks) > 1:
            message = f"📃 Agregué **{len(tracks)}** canciones a la cola."
        elif was_busy:
            message = f"➕ Agregada a la cola (#{len(player.queue)}): **{truncate(tracks[0].title, 150)}**"
        else:
            message = f"🔎 Cargando **{truncate(tracks[0].title, 150)}**…"
        await interaction.followup.send(message)

    @app_commands.command(name="pausa", description="Pausa la canción actual")
    async def pause(self, interaction: discord.Interaction) -> None:
        if not self._controlling_player(interaction).pause():
            raise UserFacingError("No hay nada sonando.")
        await interaction.response.send_message("⏸️ Pausado.")

    @app_commands.command(name="continuar", description="Reanuda la canción pausada")
    async def resume(self, interaction: discord.Interaction) -> None:
        if not self._controlling_player(interaction).resume():
            raise UserFacingError("No hay nada en pausa.")
        await interaction.response.send_message("▶️ Reanudado.")

    @app_commands.command(name="saltar", description="Salta a la siguiente canción")
    async def skip(self, interaction: discord.Interaction) -> None:
        player = self._controlling_player(interaction)
        if player.current is None:
            raise UserFacingError("No hay nada sonando.")
        title = player.current.title
        player.skip()
        await interaction.response.send_message(f"⏭️ Saltada: **{truncate(title, 150)}**")

    @app_commands.command(name="detener", description="Detiene la música y vacía la cola")
    async def stop(self, interaction: discord.Interaction) -> None:
        self._controlling_player(interaction).stop()
        await interaction.response.send_message("⏹️ Música detenida y cola vaciada.")

    @app_commands.command(name="sonando", description="Muestra la canción actual")
    async def now_playing(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        player = self.players.get(interaction.guild.id)
        if player is None or player.current is None:
            raise UserFacingError("No hay nada sonando.")
        await interaction.response.send_message(embed=now_playing_embed(player.current, player))

    # ---- Cola -----------------------------------------------------------------

    @app_commands.command(name="cola", description="Muestra la cola de reproducción")
    @app_commands.describe(pagina="Página de la cola")
    async def queue(self, interaction: discord.Interaction, pagina: app_commands.Range[int, 1] = 1) -> None:
        assert interaction.guild is not None
        player = self.players.get(interaction.guild.id)
        if player is None or not player.is_busy:
            raise UserFacingError("La cola está vacía.")
        await interaction.response.send_message(embed=queue_embed(player, pagina))

    @app_commands.command(name="quitar", description="Quita una canción de la cola")
    @app_commands.describe(posicion="Número de la canción en /cola")
    async def remove(self, interaction: discord.Interaction, posicion: app_commands.Range[int, 1]) -> None:
        player = self._controlling_player(interaction)
        if posicion > len(player.queue):
            raise UserFacingError(f"La cola solo tiene {len(player.queue)} canciones.")
        track = player.queue[posicion - 1]
        del player.queue[posicion - 1]
        await interaction.response.send_message(f"🗑️ Quitada: **{truncate(track.title, 150)}**")

    @app_commands.command(name="mover", description="Cambia de posición una canción de la cola")
    @app_commands.describe(desde="Posición actual", hasta="Nueva posición")
    async def move(
        self,
        interaction: discord.Interaction,
        desde: app_commands.Range[int, 1],
        hasta: app_commands.Range[int, 1],
    ) -> None:
        player = self._controlling_player(interaction)
        size = len(player.queue)
        if desde > size or hasta > size:
            raise UserFacingError(f"La cola solo tiene {size} canciones.")
        track = player.queue[desde - 1]
        del player.queue[desde - 1]
        player.queue.insert(hasta - 1, track)
        await interaction.response.send_message(f"↕️ **{truncate(track.title, 150)}** ahora está en la posición {hasta}.")

    @app_commands.command(name="aleatorio", description="Mezcla la cola")
    async def shuffle(self, interaction: discord.Interaction) -> None:
        player = self._controlling_player(interaction)
        if len(player.queue) < 2:
            raise UserFacingError("No hay suficientes canciones en la cola para mezclar.")
        tracks = list(player.queue)
        random.shuffle(tracks)
        player.queue.clear()
        player.queue.extend(tracks)
        await interaction.response.send_message(f"🔀 Cola mezclada ({len(tracks)} canciones).")

    @app_commands.command(name="limpiar", description="Vacía la cola sin cortar la canción actual")
    async def clear(self, interaction: discord.Interaction) -> None:
        player = self._controlling_player(interaction)
        count = len(player.queue)
        player.queue.clear()
        await interaction.response.send_message(f"🧹 Cola vaciada ({count} canciones).")

    # ---- Ajustes --------------------------------------------------------------

    @app_commands.command(name="repetir", description="Repite la canción actual o toda la cola")
    @app_commands.describe(modo="Qué repetir")
    @app_commands.choices(
        modo=[
            app_commands.Choice(name="Desactivar", value=LoopMode.OFF.value),
            app_commands.Choice(name="Canción actual", value=LoopMode.TRACK.value),
            app_commands.Choice(name="Toda la cola", value=LoopMode.QUEUE.value),
        ]
    )
    async def loop(self, interaction: discord.Interaction, modo: app_commands.Choice[str]) -> None:
        player = self._controlling_player(interaction)
        player.loop_mode = LoopMode(modo.value)
        icons = {LoopMode.OFF: "➡️", LoopMode.TRACK: "🔂", LoopMode.QUEUE: "🔁"}
        await interaction.response.send_message(f"{icons[player.loop_mode]} Repetición: **{modo.name}**")

    @app_commands.command(name="volumen", description="Muestra o cambia el volumen general del bot (música y sonidos)")
    @app_commands.describe(nivel=f"Porcentaje de volumen (por defecto {DEFAULT_VOLUME:.0%})")
    async def volume(
        self, interaction: discord.Interaction, nivel: app_commands.Range[int, 0, int(MAX_VOLUME * 100)] | None = None
    ) -> None:
        assert interaction.guild is not None
        if nivel is None:
            current = get_volume(interaction.guild.id)
            await interaction.response.send_message(f"🔊 Volumen: **{current:.0%}** (por defecto {DEFAULT_VOLUME:.0%})")
            return

        # Si el bot está en una llamada, solo puede cambiarlo alguien de esa llamada.
        vc = interaction.guild.voice_client
        member = interaction.user
        assert isinstance(member, discord.Member)
        if vc and (member.voice is None or member.voice.channel != vc.channel):
            raise UserFacingError(f"Tienes que estar en {vc.channel.mention} para cambiar el volumen.")  # type: ignore[union-attr]

        set_volume(interaction.guild.id, nivel / 100)
        player = self.players.get(interaction.guild.id)
        if player:
            player.apply_volume(nivel / 100)
        await interaction.response.send_message(f"🔊 Volumen general: **{nivel}%**")

    # ---- Eventos --------------------------------------------------------------

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        guild = member.guild
        player = self.players.get(guild.id)

        # Al bot lo desconectaron a mano (o se cayó la conexión): limpiar el reproductor.
        if self.bot.user and member.id == self.bot.user.id:
            if after.channel is None:
                self._cancel_alone_timer(guild.id)
                if player:
                    await player.close()
            elif before.channel != after.channel:
                vc = guild.voice_client
                if vc and self._is_alone(vc):
                    self._schedule_alone_timer(guild)
                else:
                    self._cancel_alone_timer(guild.id)
            return

        vc = guild.voice_client
        if vc is None:
            return

        # Alguien entró al canal del bot: cancelar la cuenta regresiva.
        if not member.bot and after.channel == vc.channel and before.channel != vc.channel:
            self._cancel_alone_timer(guild.id)
            return

        # Alguien salió del canal del bot: si quedó solo, se va tras un rato.
        if before.channel == vc.channel and after.channel != vc.channel and self._is_alone(vc):
            self._schedule_alone_timer(guild)

    @staticmethod
    def _is_alone(vc: discord.VoiceProtocol) -> bool:
        channel = vc.channel  # type: ignore[attr-defined]
        return not any(not m.bot for m in channel.members)

    async def _leave_if_still_alone(self, guild: discord.Guild) -> None:
        try:
            await asyncio.sleep(ALONE_TIMEOUT)
            vc = guild.voice_client
            if vc is None or not self._is_alone(vc):
                return
            player = self.players.get(guild.id)
            if player:
                await player.send("👋 Me quedé solo, así que me voy.")
                await player.close()
            else:
                await vc.disconnect(force=True)
        finally:
            if self._alone_tasks.get(guild.id) is asyncio.current_task():
                self._alone_tasks.pop(guild.id, None)
