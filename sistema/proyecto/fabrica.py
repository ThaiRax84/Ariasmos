import json
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

RUTA = Path(__file__).resolve().parents[1] / "instalacion" / "fabrica.json"
CLAVES = {"central", "licencias", "actualizaciones"}


def leer():
    try:
        datos = json.loads(RUTA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ImproperlyConfigured("No se pudieron leer los valores de fábrica.")
    if not isinstance(datos, dict) or not set(datos) <= CLAVES:
        raise ImproperlyConfigured("Los valores de fábrica no son válidos.")
    return datos
