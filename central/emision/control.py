import base64
import os
import tempfile
from pathlib import Path

from django.conf import settings

from . import llave

SIN_CODIGO = "sin código"


def _linea(negocio, codigo):
    publica = base64.b64encode(llave.publica()).decode("ascii")
    return f"{negocio.nombre}: [ID: {negocio.pk}, llave_pública: {publica}, licencia: {codigo}]"


def _es_de(linea, negocio):
    return f"[ID: {negocio.pk}," in linea


def _escribir(ruta, lineas):
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=ruta.parent, delete=False
    ) as temporal:
        temporal.write("".join(f"{linea}\n" for linea in lineas))
    os.chmod(temporal.name, 0o600)
    os.replace(temporal.name, ruta)


def anotar(negocio, codigo=SIN_CODIGO):
    """Deja un renglón por negocio en el archivo de control del dueño, con el último código sacado."""
    ruta = Path(settings.RUTA_LICENCIAS_EN_ALTA)
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    nueva = _linea(negocio, codigo)
    if any(_es_de(linea, negocio) for linea in lineas):
        lineas = [nueva if _es_de(linea, negocio) else linea for linea in lineas]
    else:
        lineas.append(nueva)
    _escribir(ruta, lineas)
    return ruta


def codigo_anotado(negocio):
    ruta = Path(settings.RUTA_LICENCIAS_EN_ALTA)
    if not ruta.exists():
        return None
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if _es_de(linea, negocio) and linea.endswith("]"):
            codigo = linea.rsplit("licencia: ", 1)[-1][:-1]
            return None if codigo == SIN_CODIGO else codigo
    return None
