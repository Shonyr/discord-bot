"""Volumen general del bot por servidor (música y sonidos), guardado en data/volumen.json.

Al volumen por defecto, la música y los sonidos quedan nivelados entre sí (ver los límites de
bot/cogs/sounds/library.py). Cambiarlo los mueve a los dos por igual.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_VOLUME = 0.5
MAX_VOLUME = 1.5
_PATH = Path(__file__).resolve().parents[2] / "data" / "volumen.json"
_volumes: dict[int, float] | None = None


def _load() -> dict[int, float]:
    global _volumes
    if _volumes is None:
        try:
            raw = json.loads(_PATH.read_text(encoding="utf-8"))
            _volumes = {int(k): min(max(float(v), 0.0), MAX_VOLUME) for k, v in raw.items()}
        except FileNotFoundError:
            _volumes = {}
        except (ValueError, TypeError, AttributeError) as e:
            log.warning("No pude leer %s (%s); se usan los valores por defecto", _PATH.name, e)
            _volumes = {}
    return _volumes


def get_volume(guild_id: int) -> float:
    """Volumen para la música (1.0 = 100 %)."""
    return _load().get(guild_id, DEFAULT_VOLUME)


def get_sound_volume(guild_id: int) -> float:
    """Volumen para los sonidos: al volumen por defecto suenan tal como se nivelaron (factor 1)."""
    return get_volume(guild_id) / DEFAULT_VOLUME


def set_volume(guild_id: int, volume: float) -> None:
    volumes = _load()
    volumes[guild_id] = volume
    _PATH.parent.mkdir(exist_ok=True)
    tmp = _PATH.with_name(f".{_PATH.name}.tmp")
    tmp.write_text(json.dumps({str(k): v for k, v in volumes.items()}, indent=2), encoding="utf-8")
    os.replace(tmp, _PATH)
