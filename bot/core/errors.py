from discord import app_commands


class UserFacingError(app_commands.AppCommandError):
    """Error cuyo mensaje se le muestra tal cual al usuario.

    Lánzalo desde cualquier comando (`raise UserFacingError("No estás en un canal de voz.")`)
    y el manejador global de errores responde por ti, sin ensuciar los logs.
    """
