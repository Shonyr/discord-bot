"""Comandos de sonidos: el bot entra a tu canal, reproduce el sonido y se va."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.bot import Bot
from bot.core.errors import UserFacingError
from bot.utils.formatting import COLOR, truncate
from bot.utils.volume import get_sound_volume

from . import links
from .library import MAX_NAME_LENGTH, MAX_UPLOAD_MB, MAX_UPLOAD_SECONDS, SOUNDS_DIR, SoundLibrary, normalize_name
from .overlay import MAX_SOUND_SECONDS, SoundOverlay, open_sound

log = logging.getLogger(__name__)

IDLE_WAIT = 2.0  # segundos máximos esperando a que termine de cerrarse el audio anterior


@dataclass
class _Session:
    # El bot entró al canal solo para los sonidos: al terminar se va (si no quedó música).
    connected_here: bool


class Sounds(commands.Cog, name="Sonidos"):
    """Sonidos cortos para la llamada, sacados de la carpeta sounds/."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self._sessions: dict[int, _Session] = {}
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self.library = SoundLibrary(bot.settings.ffmpeg_path)
        self._sync_task: asyncio.Task[None] | None = None

    async def cog_load(self) -> None:
        # Procesa en segundo plano los archivos puestos a mano en la carpeta; el bot responde mientras tanto.
        self._sync_task = asyncio.create_task(self._sync_library())

    async def _sync_library(self) -> None:
        try:
            count = await self.library.sync()
            if count:
                log.info("Sonidos nuevos procesados: %d", count)
        except Exception:
            log.exception("Error revisando la carpeta de sonidos")

    async def cog_unload(self) -> None:
        if self._sync_task:
            self._sync_task.cancel()
        for guild_id, session in list(self._sessions.items()):
            guild = self.bot.get_guild(guild_id)
            if session.connected_here and guild and guild.voice_client and not self._music_player(guild):
                await guild.voice_client.disconnect(force=True)
        self._sessions.clear()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            raise UserFacingError("Los sonidos solo funcionan dentro de un servidor.")
        return True

    # ---- Autocompletado ---------------------------------------------------------

    async def sound_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        query = normalize_name(current)
        names = [n for n in self.library.names() if query in n]
        # Primero los que empiezan con lo escrito, luego los que solo lo contienen.
        names.sort(key=lambda n: not n.startswith(query))
        return [app_commands.Choice(name=n, value=n) for n in names[:25]]

    # ---- Comandos ---------------------------------------------------------------

    @app_commands.command(name="sonidos", description="Reproduce un sonido en tu canal, o lista los que hay")
    @app_commands.describe(nombre="El sonido a reproducir (déjalo vacío para ver la lista)")
    @app_commands.autocomplete(nombre=sound_autocomplete)
    async def sounds(self, interaction: discord.Interaction, nombre: str | None = None) -> None:
        if not nombre:
            await interaction.response.send_message(embed=self._list_embed(), ephemeral=True)
            return

        if not self.library.exists(nombre):
            raise UserFacingError(f"No existe el sonido `{nombre}`. Usa `/sonidos` para ver la lista.")
        channel = self._user_voice_channel(interaction)

        await interaction.response.defer(ephemeral=True)
        path = await self.library.ready_path(nombre)  # si es nuevo en la carpeta, se procesa aquí
        if path is None:
            raise UserFacingError(f"El sonido `{nombre}` ya no existe.")
        await self._play(channel, path)
        await interaction.followup.send(f"🔊 **{path.stem}**", ephemeral=True)

    @app_commands.command(name="sonido-subir", description="Agrega un sonido desde un archivo de audio o video")
    @app_commands.describe(
        nombre="Cómo se va a llamar (letras, números, - y _)",
        archivo=f"Audio o video de hasta {MAX_UPLOAD_SECONDS} s y {MAX_UPLOAD_MB} MB",
        inicio=f"Desde qué momento tomar los {MAX_SOUND_SECONDS} s, ej: 1:23 (por defecto, el principio)",
        reemplazar="Si ya existe uno con ese nombre, reemplazarlo",
    )
    async def upload(
        self,
        interaction: discord.Interaction,
        nombre: str,
        archivo: discord.Attachment,
        inicio: str | None = None,
        reemplazar: bool = False,
    ) -> None:
        name = self._check_new_name(nombre, reemplazar)
        start = links.parse_time(inicio) if inicio else 0.0
        if archivo.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise UserFacingError(f"El archivo pesa más de {MAX_UPLOAD_MB} MB.")
        content_type = (archivo.content_type or "").split(";")[0]
        if content_type and not content_type.startswith(("audio/", "video/")):
            raise UserFacingError("Eso no parece un archivo de audio o video.")

        await interaction.response.defer()
        entry = await self._add_from_attachment(archivo, name, interaction.user, start)
        await self._announce_new(interaction, name, entry, reemplazar)

    @app_commands.command(name="sonido-subir-yt", description="Agrega un sonido desde un enlace (YouTube, TikTok, X, SoundCloud…)")
    @app_commands.describe(
        nombre="Cómo se va a llamar (letras, números, - y _)",
        enlace="Enlace al video o audio",
        inicio=f"Desde qué momento tomar los {MAX_SOUND_SECONDS} s, ej: 1:23 (si el enlace trae ?t=, se usa ese)",
        reemplazar="Si ya existe uno con ese nombre, reemplazarlo",
    )
    async def upload_link(
        self,
        interaction: discord.Interaction,
        nombre: str,
        enlace: str,
        inicio: str | None = None,
        reemplazar: bool = False,
    ) -> None:
        name = self._check_new_name(nombre, reemplazar)
        start = links.parse_time(inicio) if inicio else None

        await interaction.response.defer()
        entry, title = await self._add_from_link(enlace, name, interaction.user, start)
        await self._announce_new(interaction, name, entry, reemplazar, f" desde *{truncate(title, 80)}*")

    def _check_new_name(self, nombre: str, reemplazar: bool) -> str:
        name = normalize_name(nombre)
        if not name:
            raise UserFacingError(f"El nombre debe tener letras o números (máximo {MAX_NAME_LENGTH}).")
        if self.library.exists(name) and not reemplazar:
            raise UserFacingError(f"Ya existe `{name}`. Usa `reemplazar: True` para cambiarlo.")
        return name

    async def _announce_new(
        self, interaction: discord.Interaction, name: str, entry, reemplazar: bool, source_text: str = ""
    ) -> None:
        log.info("%s agregó el sonido %s (%s)", interaction.user, name, entry.origen)
        verb = "reemplazó" if reemplazar else "agregó"
        moment = f" (a partir de {links.format_time(entry.inicio)})" if entry.inicio else ""
        await interaction.followup.send(f"🆕 {interaction.user.mention} {verb} el sonido **{name}**{source_text}{moment}.")

    async def _add_from_attachment(
        self, archivo: discord.Attachment, name: str, user: discord.abc.User, start: float
    ):  # -> CatalogEntry
        SOUNDS_DIR.mkdir(exist_ok=True)
        download = SOUNDS_DIR / f".upload-{uuid.uuid4().hex}{Path(archivo.filename).suffix[:10]}"
        try:
            await archivo.save(download)
            return await self.library.add(
                download, name, user, origen="discord", start=start, max_seconds=MAX_UPLOAD_SECONDS
            )
        finally:
            download.unlink(missing_ok=True)

    async def _add_from_link(self, url: str, name: str, user: discord.abc.User, start: float | None):
        # Todo lo de enlaces vive en links.py: si yt-dlp falla, solo falla esto, con un mensaje claro.
        clip = await links.download_clip(url, start, SOUNDS_DIR, self.bot.settings.ffmpeg_path)
        try:
            entry = await self.library.add(
                clip.path, name, user, origen="enlace", fuente=url.strip(), inicio=clip.start
            )
        finally:
            clip.path.unlink(missing_ok=True)
        return entry, clip.title

    @app_commands.command(name="sonido-borrar", description="Elimina un sonido")
    @app_commands.describe(nombre="El sonido a eliminar")
    @app_commands.autocomplete(nombre=sound_autocomplete)
    async def delete(self, interaction: discord.Interaction, nombre: str) -> None:
        name = normalize_name(nombre)
        if not await self.library.delete(name):
            raise UserFacingError(f"No existe el sonido `{nombre}`.")
        log.info("%s borró el sonido %s", interaction.user, name)
        await interaction.response.send_message(f"🗑️ {interaction.user.mention} borró el sonido **{name}**.")

    # ---- Reproducción -----------------------------------------------------------

    def _list_embed(self) -> discord.Embed:
        names = self.library.names()
        embed = discord.Embed(title="🔊 Sonidos", color=COLOR)
        if names:
            embed.description = truncate(" · ".join(f"`{n}`" for n in names), 4000)
            embed.set_footer(text=f"{len(names)} sonidos · /sonidos <nombre> para reproducir · /sonido-subir para agregar")
        else:
            embed.description = "No hay sonidos todavía. Agrega uno con `/sonido-subir`."
        return embed

    def _music_player(self, guild: discord.Guild):  # -> GuildPlayer | None
        music = self.bot.get_cog("Música")
        return getattr(music, "players", {}).get(guild.id)

    def _user_voice_channel(self, interaction: discord.Interaction) -> discord.VoiceChannel | discord.StageChannel:
        member = interaction.user
        assert isinstance(member, discord.Member)
        if member.voice is None or member.voice.channel is None:
            raise UserFacingError("Tienes que estar en un canal de voz.")

        channel = member.voice.channel
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.connect and perms.speak):
            raise UserFacingError(f"No tengo permisos para entrar o hablar en {channel.mention}.")

        vc = channel.guild.voice_client
        player = self._music_player(channel.guild)
        if vc and vc.channel != channel and player and player.is_busy:
            raise UserFacingError(f"Estoy poniendo música en {vc.channel.mention}.")  # type: ignore[union-attr]
        return channel

    async def _play(self, channel: discord.VoiceChannel | discord.StageChannel, path: Path) -> None:
        guild = channel.guild
        sound = await open_sound(path, self.bot.settings.ffmpeg_path, get_sound_volume(guild.id))
        try:
            async with self._locks[guild.id]:
                vc = await self._connect(channel)
                await self._start(vc, sound)
        except BaseException:
            sound.cleanup()
            raise

    async def _connect(self, channel: discord.VoiceChannel | discord.StageChannel) -> discord.VoiceClient:
        guild = channel.guild
        vc = guild.voice_client
        try:
            if vc is None:
                vc = await channel.connect(timeout=15, self_deaf=True)
                self._sessions[guild.id] = _Session(connected_here=True)
            elif vc.channel != channel:
                await vc.move_to(channel)  # type: ignore[attr-defined]
        except asyncio.TimeoutError as e:
            raise UserFacingError("No pude conectarme al canal de voz (tiempo agotado).") from e
        self._sessions.setdefault(guild.id, _Session(connected_here=False))
        return vc  # type: ignore[return-value]

    async def _start(self, vc: discord.VoiceClient, sound: discord.AudioSource) -> None:
        guild_id = vc.guild.id
        current = vc.source if (vc.is_playing() or vc.is_paused()) else None

        # Ya hay un sonido (quizás encima de música): el nuevo reemplaza al anterior.
        if isinstance(current, SoundOverlay) and current.play(sound):
            if vc.is_paused():
                current.hold_base = current.base is not None
                vc.resume()
            return

        # Está sonando música: se envuelve para pausarla mientras suena el sonido.
        if current is not None and not isinstance(current, SoundOverlay):
            overlay = SoundOverlay(current, self._sound_end_callback(guild_id))
            overlay.hold_base = vc.is_paused()
            overlay.play(sound)
            vc.source = overlay  # también reanuda si estaba en pausa
            return

        # Nada sonando (o un sonido terminando de cerrarse).
        loop = asyncio.get_running_loop()
        deadline = loop.time() + IDLE_WAIT
        while vc.is_playing() and loop.time() < deadline:
            await asyncio.sleep(0.05)
        if vc.is_playing() or vc.is_paused():
            vc.stop()
        overlay = SoundOverlay(None, lambda: None)
        overlay.play(sound)
        vc.play(overlay, after=lambda _: loop.call_soon_threadsafe(self._schedule_leave, guild_id))

    def _sound_end_callback(self, guild_id: int):
        loop = asyncio.get_running_loop()
        return lambda: loop.call_soon_threadsafe(self._on_sound_over_music_end, guild_id)

    def _on_sound_over_music_end(self, guild_id: int) -> None:
        """Terminó un sonido que interrumpía la música: si la música estaba en pausa, sigue en pausa."""
        guild = self.bot.get_guild(guild_id)
        vc = guild.voice_client if guild else None
        source = vc.source if vc and (vc.is_playing() or vc.is_paused()) else None  # type: ignore[union-attr]
        if isinstance(source, SoundOverlay) and source.hold_base and not source.has_sound:
            vc.pause()  # type: ignore[union-attr]
            source.hold_base = False

    def _schedule_leave(self, guild_id: int) -> None:
        asyncio.create_task(self._leave_if_done(guild_id))

    async def _leave_if_done(self, guild_id: int) -> None:
        async with self._locks[guild_id]:
            guild = self.bot.get_guild(guild_id)
            session = self._sessions.get(guild_id)
            vc = guild.voice_client if guild else None
            if guild is None or session is None or vc is None:
                return
            if not session.connected_here or vc.is_playing() or vc.is_paused():  # type: ignore[attr-defined]
                return
            if self._music_player(guild):
                # Alguien puso música mientras tanto: ahora el bot se queda y la música decide cuándo irse.
                session.connected_here = False
                return
            await vc.disconnect(force=True)
            self._sessions.pop(guild_id, None)

    # ---- Eventos ----------------------------------------------------------------

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        if self.bot.user and member.id == self.bot.user.id and after.channel is None:
            self._sessions.pop(member.guild.id, None)
