"""Biblioteca de sonidos: carpeta sounds/ + catálogo.

Cada sonido se procesa una sola vez, al entrar: se recorta a MAX_SOUND_SECONDS, se corrige el volumen
si es extremo y se guarda como sounds/<nombre>.ogg. El catálogo (sounds/catalogo.json) registra lo
procesado; al reproducir, el archivo ya está listo y suena tal cual.

Los archivos que se dejan a mano en la carpeta se detectan al arrancar el bot (o al usarlos, lo que
pase primero) y se procesan igual: el original se reemplaza por el .ogg procesado.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import discord

from bot.core.errors import UserFacingError

from .overlay import MAX_SOUND_SECONDS

log = logging.getLogger(__name__)

SOUNDS_DIR = Path(__file__).resolve().parents[3] / "sounds"
CATALOG_NAME = "catalogo.json"
AUDIO_EXTENSIONS = {".mp3", ".ogg", ".opus", ".wav", ".m4a", ".aac", ".flac", ".webm", ".mp4", ".mov"}

MAX_NAME_LENGTH = 32
MAX_UPLOAD_MB = 10
MAX_UPLOAD_SECONDS = 60  # subidas más largas se rechazan (los archivos puestos a mano no tienen límite)
FFMPEG_TIMEOUT = 60

# Volumen, nivelado con la música: YouTube normaliza a ≈ -14 LUFS y el bot la pone al 50 % (≈ -20 LUFS).
# Solo se corrigen los extremos; lo que está entre medio queda tal cual, para que lo ruidoso siga siéndolo.
# (LUFS = volumen percibido; más cerca de 0 es más fuerte. Un "earrape" anda por -3.)
QUIET_FLOOR_LUFS = -24.0  # más bajo que esto se sube hasta aquí
LOUD_CAP_LUFS = -14.0  # más fuerte que esto se baja hasta aquí
MAX_BOOST_DB = 20.0  # para no amplificar el ruido de fondo de un audio casi mudo
MAX_PEAK_DB = -1.0  # al subir el volumen, los picos no pasan de aquí (evita que sature)

_DURATION_RE = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
_JSON_RE = re.compile(r"\{[^{}]*\}")


def normalize_name(raw: str) -> str:
    """'Sad Violín!' -> 'sad-violin'. Solo letras, números, '-' y '_', para usarlo de nombre de archivo."""
    text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower().strip()
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^a-z0-9_-]", "", text)
    return re.sub(r"-{2,}", "-", text).strip("-_")[:MAX_NAME_LENGTH]


@dataclass
class CatalogEntry:
    archivo: str
    duracion: float  # segundos, ya recortado
    volumen_original_lufs: float | None
    ajuste_db: float
    origen: str  # "discord", "enlace" o "carpeta"
    agregado_por: str | None
    agregado_el: str
    # Tamaño y fecha del .ogg procesado: si no coinciden, alguien lo cambió a mano y se reprocesa.
    bytes: int
    mtime_ns: int
    fuente: str | None = None  # enlace de donde se sacó, si vino de uno
    inicio: float = 0.0  # segundo del original desde el que se tomó


class SoundLibrary:
    def __init__(self, ffmpeg_path: str, directory: Path = SOUNDS_DIR) -> None:
        self.ffmpeg_path = ffmpeg_path
        self.dir = directory
        self.catalog_path = directory / CATALOG_NAME
        self.catalog: dict[str, CatalogEntry] = self._load_catalog()
        self._lock = asyncio.Lock()  # un solo procesado a la vez (y nunca el mismo archivo dos veces)

    # ---- Consulta ---------------------------------------------------------------

    def names(self) -> list[str]:
        """Todos los sonidos, procesados o recién puestos en la carpeta. Se lee la carpeta cada vez."""
        return sorted(self._files_on_disk())

    def exists(self, name: str) -> bool:
        return normalize_name(name) in self._files_on_disk()

    async def ready_path(self, name: str) -> Path | None:
        """Archivo listo para reproducir; si es nuevo o cambió, lo procesa primero."""
        name = normalize_name(name)
        async with self._lock:
            path = self._files_on_disk().get(name)
            if path is None:
                return None
            if not self._is_processed(name, path):
                await self._process(path, name, origen="carpeta", agregado_por=None)
            return self.dir / self.catalog[name].archivo

    # ---- Cambios ----------------------------------------------------------------

    async def add(
        self,
        source: Path,
        name: str,
        user: discord.abc.User,
        *,
        origen: str,
        start: float = 0.0,
        max_seconds: float | None = None,
        fuente: str | None = None,
        inicio: float | None = None,
    ) -> CatalogEntry:
        """Procesa un archivo (subido o descargado de un enlace) y lo agrega, o reemplaza, como `name`.

        `start` es desde dónde cortar `source`; `inicio` es lo que se anota en el catálogo (para un
        enlace, el tramo ya viene cortado, así que `start` es 0 pero `inicio` es el del video).
        """
        async with self._lock:
            old = self._files_on_disk().get(name)
            entry = await self._process(
                source, name, origen=origen, agregado_por=str(user), start=start, max_seconds=max_seconds
            )
            if fuente is not None or inicio is not None:
                entry.fuente = fuente
                entry.inicio = inicio if inicio is not None else start
                self._save_catalog()
            if old and old.name != entry.archivo:
                old.unlink(missing_ok=True)
            return entry

    async def delete(self, name: str) -> bool:
        name = normalize_name(name)
        async with self._lock:
            path = self._files_on_disk().get(name)
            if path is None:
                return False
            path.unlink(missing_ok=True)
            if self.catalog.pop(name, None):
                self._save_catalog()
            return True

    async def sync(self) -> int:
        """Procesa los archivos nuevos de la carpeta y limpia del catálogo los que ya no están."""
        removed = [n for n, e in self.catalog.items() if not (self.dir / e.archivo).is_file()]
        for name in removed:
            del self.catalog[name]
        if removed:
            self._save_catalog()

        processed = 0
        for name, path in self._files_on_disk().items():
            async with self._lock:
                # Se vuelve a mirar dentro del lock: quizás alguien lo usó mientras tanto y ya se procesó.
                path = self._files_on_disk().get(name)
                if path is None or self._is_processed(name, path):
                    continue
                try:
                    await self._process(path, name, origen="carpeta", agregado_por=None)
                    processed += 1
                except UserFacingError as e:
                    log.warning("No se pudo procesar %s: %s", path.name, e)
        return processed

    # ---- Internos ---------------------------------------------------------------

    def _files_on_disk(self) -> dict[str, Path]:
        if not self.dir.is_dir():
            return {}
        files: dict[str, Path] = {}
        for path in sorted(self.dir.iterdir()):
            if path.name.startswith(".") or path.suffix.lower() not in AUDIO_EXTENSIONS or not path.is_file():
                continue
            name = normalize_name(path.stem)
            if not name:
                continue
            # Si hay dos archivos con el mismo nombre (bruh.ogg ya procesado y un bruh.mp3 nuevo),
            # gana el que no está procesado: es el que alguien acaba de poner para reemplazarlo.
            if name not in files or self._is_processed(name, files[name]):
                files[name] = path
        return files

    def _is_processed(self, name: str, path: Path) -> bool:
        entry = self.catalog.get(name)
        if entry is None or entry.archivo != path.name:
            return False
        stat = path.stat()
        return entry.bytes == stat.st_size and entry.mtime_ns == stat.st_mtime_ns

    async def _process(
        self,
        source: Path,
        name: str,
        *,
        origen: str,
        agregado_por: str | None,
        start: float = 0.0,
        max_seconds: float | None = None,
    ) -> CatalogEntry:
        loudness, peak, duration = await self._measure(source, start)
        if max_seconds is not None and duration is not None and duration > max_seconds:
            raise UserFacingError(f"El archivo dura más de {max_seconds:.0f} s; súbelo ya recortado.")
        if start and duration is not None and start >= duration:
            raise UserFacingError(f"El inicio ({start:.0f} s) es posterior al final del archivo ({duration:.0f} s).")
        gain = _volume_adjustment(loudness, peak)
        seek = ["-ss", f"{start:.2f}"] if start else []

        self.dir.mkdir(exist_ok=True)
        dest = self.dir / f"{name}.ogg"
        tmp = self.dir / f".{name}.tmp.ogg"
        volume = ["-af", f"volume={gain:.1f}dB"] if abs(gain) >= 0.5 else []
        try:
            returncode, output = await self._ffmpeg(
                "-y", *seek, "-i", str(source), "-vn", "-t", str(MAX_SOUND_SECONDS), *volume,
                "-ac", "2", "-ar", "48000", "-c:a", "libopus", "-b:a", "128k", str(tmp),
            )  # fmt: skip
            if returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                log.warning("FFmpeg no pudo convertir %s: %s", source.name, output[-500:])
                raise UserFacingError("No pude leer ese archivo como audio.")
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

        if source.resolve() != dest.resolve() and source.parent.resolve() == self.dir.resolve():
            source.unlink(missing_ok=True)  # el original puesto a mano ya quedó convertido en el .ogg

        stat = dest.stat()
        entry = CatalogEntry(
            archivo=dest.name,
            duracion=round(min(max((duration or MAX_SOUND_SECONDS) - start, 0), MAX_SOUND_SECONDS), 2),
            volumen_original_lufs=round(loudness, 1) if loudness is not None else None,
            ajuste_db=round(gain, 1) if abs(gain) >= 0.5 else 0.0,
            origen=origen,
            agregado_por=agregado_por,
            agregado_el=datetime.now().isoformat(timespec="seconds"),
            bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            inicio=round(start, 2),
        )
        self.catalog[name] = entry
        self._save_catalog()
        log.info("Sonido procesado: %s (%+.1f dB, origen %s)", name, entry.ajuste_db, origen)
        return entry

    async def _measure(self, source: Path, start: float = 0.0) -> tuple[float | None, float | None, float | None]:
        """(volumen en LUFS, pico en dB, duración total del original). Solo analiza lo que se va a usar."""
        seek = ["-ss", f"{start:.2f}"] if start else []
        _, output = await self._ffmpeg(
            *seek, "-t", str(MAX_SOUND_SECONDS), "-i", str(source),
            "-af", "loudnorm=print_format=json", "-f", "null", "-",
        )  # fmt: skip
        match = _DURATION_RE.search(output)
        duration = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]) if match else None
        try:
            stats = json.loads(_JSON_RE.findall(output)[-1])
            loudness, peak = float(stats["input_i"]), float(stats["input_tp"])
        except (IndexError, KeyError, ValueError):
            log.warning("No pude medir el volumen de %s; se deja tal cual", source.name)
            return None, None, duration
        if not (math.isfinite(loudness) and math.isfinite(peak)):  # silencio total
            return None, None, duration
        return loudness, peak, duration

    async def _ffmpeg(self, *args: str) -> tuple[int, str]:
        return await run_ffmpeg(self.ffmpeg_path, *args)

    def _load_catalog(self) -> dict[str, CatalogEntry]:
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            return {name: CatalogEntry(**data) for name, data in raw.items()}
        except FileNotFoundError:
            return {}
        except (ValueError, TypeError) as e:
            # Catálogo roto: se empieza de cero y los sonidos se vuelven a procesar
            # (ya están nivelados, así que casi no cambian).
            log.warning("No pude leer %s (%s); se reconstruye", self.catalog_path.name, e)
            return {}

    def _save_catalog(self) -> None:
        self.dir.mkdir(exist_ok=True)
        tmp = self.catalog_path.with_name(f".{CATALOG_NAME}.tmp")
        data = {name: asdict(entry) for name, entry in sorted(self.catalog.items())}
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.catalog_path)


async def run_ffmpeg(ffmpeg_path: str, *args: str) -> tuple[int, str]:
    """Ejecuta FFmpeg sin bloquear el bot. Devuelve (código de salida, lo que escribió en stderr)."""
    try:
        process = await asyncio.create_subprocess_exec(
            ffmpeg_path, "-hide_banner", "-nostdin", *args,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
    except FileNotFoundError as e:
        raise UserFacingError("No encontré FFmpeg en este PC.") from e
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=FFMPEG_TIMEOUT)
    except asyncio.TimeoutError as e:
        process.kill()
        await process.wait()
        raise UserFacingError("El archivo tardó demasiado en procesarse.") from e
    return process.returncode or 0, stderr.decode(errors="replace")


def _volume_adjustment(loudness: float | None, peak: float | None) -> float:
    """Cuántos dB subir o bajar (0 si el volumen ya está dentro de lo razonable)."""
    if loudness is None or peak is None:
        return 0.0
    if loudness > LOUD_CAP_LUFS:
        return LOUD_CAP_LUFS - loudness
    if loudness < QUIET_FLOOR_LUFS:
        return max(0.0, min(QUIET_FLOOR_LUFS - loudness, MAX_BOOST_DB, MAX_PEAK_DB - peak))
    return 0.0
