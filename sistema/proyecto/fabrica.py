import json
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

RUTA = Path(__file__).resolve().parents[1] / "instalacion" / "fabrica.json"

logger = logging.getLogger(__name__)


HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?")


def _central_valida(valor):
    if not isinstance(valor, str) or not valor.isascii() or not valor.isprintable() or any(c.isspace() for c in valor):
        return False
    try:
        partes = urlsplit(valor)
        puerto = partes.port
    except ValueError:
        return False
    return (
        partes.scheme == "https"
        and bool(partes.hostname)
        and HOST.fullmatch(partes.hostname) is not None
        and partes.username is None
        and partes.password is None
        and (puerto is None or 1 <= puerto <= 65535)
    )


def _llaves_validas(valor):
    return isinstance(valor, list) and all(isinstance(llave, str) for llave in valor)


VALIDADORES = {
    "central": _central_valida,
    "licencias": _llaves_validas,
    "actualizaciones": lambda valor: isinstance(valor, str),
}


def leer():
    try:
        datos = json.loads(RUTA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("No se pudieron leer los valores de fábrica; el programa arranca sin ellos.")
        return {}
    if not isinstance(datos, dict):
        logger.error("Los valores de fábrica no son un objeto JSON; el programa arranca sin ellos.")
        return {}
    validos = {}
    for clave, valor in datos.items():
        if clave in VALIDADORES and VALIDADORES[clave](valor):
            validos[clave] = valor
        else:
            logger.error("El valor de fábrica %r no es válido y se descarta.", clave)
    return validos
