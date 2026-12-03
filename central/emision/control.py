import base64
import os
import tempfile
from pathlib import Path

from django.conf import settings
from nucleo import sobre

from . import llave
from .models import CodigoActivacion, Negocio

SIN_CODIGO = "sin código"
NO_GUARDADO = "sacado antes del 03/12/2026; Central no guardó su texto"
CONTEXTO = "emision|codigo"
ETIQUETA = "emision|codigos"
GRUPO = 5


def _clave():
    return sobre.derivar(bytes(settings.CLAVE_SECRETOS), ETIQUETA)


def cifrar_codigo(crudo):
    return sobre.cifrar_texto(_clave(), crudo, CONTEXTO)


def _con_guiones(crudo):
    return "-".join(crudo[i : i + GRUPO] for i in range(0, len(crudo), GRUPO))


def ultimo_codigo(negocio):
    return CodigoActivacion.objects.filter(negocio=negocio).order_by("-pk").first()


def texto_del_codigo(registro):
    if registro is None:
        return SIN_CODIGO
    if not registro.cifrado:
        return NO_GUARDADO
    return _con_guiones(sobre.descifrar_texto(_clave(), registro.cifrado, CONTEXTO))


def publica():
    return base64.b64encode(llave.publica()).decode("ascii")


def _escribir(ruta, lineas):
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=ruta.parent, delete=False
    ) as temporal:
        temporal.write("".join(f"{linea}\n" for linea in lineas))
    os.chmod(temporal.name, 0o600)
    os.replace(temporal.name, ruta)


def regenerar():
    """Reescribe desde la base el archivo de control del dueño: un renglón por negocio con su último código."""
    clave_publica = publica()
    ultimos = {}
    for registro in CodigoActivacion.objects.order_by("pk"):
        ultimos[registro.negocio_id] = registro
    lineas = [
        f"{negocio.nombre}: [ID: {negocio.pk}, llave_pública: {clave_publica}, licencia: {texto_del_codigo(ultimos.get(negocio.pk))}]"
        for negocio in Negocio.objects.order_by("creado")
    ]
    ruta = Path(settings.RUTA_LICENCIAS_EN_ALTA)
    _escribir(ruta, lineas)
    return ruta
