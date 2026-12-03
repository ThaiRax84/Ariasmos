import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

RUTA = Path(__file__).resolve().parents[1] / "instalacion" / "fabrica.json"
CLAVES = {"central", "licencias", "actualizaciones"}

logger = logging.getLogger(__name__)


def _central_valida(valor):
    if not isinstance(valor, str):
        return False
    try:
        partes = urlsplit(valor)
        return partes.scheme == "https" and bool(partes.hostname) and partes.username is None and partes.password is None
    except ValueError:
        return False


def _contenido_valido(datos):
    if not isinstance(datos, dict) or not set(datos) <= CLAVES:
        return False
    if "central" in datos and not _central_valida(datos["central"]):
        return False
    if "licencias" in datos and not (isinstance(datos["licencias"], list) and all(isinstance(llave, str) for llave in datos["licencias"])):
        return False
    return isinstance(datos.get("actualizaciones", ""), str)


def leer():
    try:
        datos = json.loads(RUTA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("No se pudieron leer los valores de fábrica; el programa arranca sin ellos.")
        return {}
    if not _contenido_valido(datos):
        logger.error("Los valores de fábrica no son válidos; el programa arranca sin ellos.")
        return {}
    return datos
