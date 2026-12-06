"""Configuración del bot, leída desde el archivo .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    token: str
    dev_guild_id: int | None
    log_level: str
    ffmpeg_path: str

    @classmethod
    def from_env(cls) -> Settings:
        load_dotenv()

        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise SystemExit("Falta DISCORD_TOKEN en el archivo .env (mira .env.example).")

        raw_guild_id = os.getenv("DEV_GUILD_ID", "").strip()
        dev_guild_id: int | None = None
        if raw_guild_id:
            try:
                dev_guild_id = int(raw_guild_id)
            except ValueError:
                raise SystemExit("DEV_GUILD_ID en .env debe ser un número (el ID del servidor).")

        return cls(
            token=token,
            dev_guild_id=dev_guild_id,
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
            ffmpeg_path=os.getenv("FFMPEG_PATH", "ffmpeg").strip() or "ffmpeg",
        )
