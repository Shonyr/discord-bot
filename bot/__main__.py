"""Punto de entrada: `python -m bot`."""

import discord

from bot.config import Settings
from bot.core.bot import Bot
from bot.core.logging_config import setup_logging


def main() -> None:
    settings = Settings.from_env()
    setup_logging(settings.log_level)

    bot = Bot(settings)
    try:
        # log_handler=None: usamos nuestra propia configuración de logging.
        bot.run(settings.token, log_handler=None)
    except discord.LoginFailure:
        raise SystemExit("[error] El token de DISCORD_TOKEN no es válido. Genera uno nuevo en el Developer Portal.")


if __name__ == "__main__":
    main()
