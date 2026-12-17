import functools
import secrets

from django.conf import settings
from django.db import transaction

from nucleo import cifrado_enlace as cifrado
from nucleo import sobre
from proyecto import instancia

SECRETOS_COMPARTIDOS = ("clave_matricula", "clave_auditoria", "clave_secretos", "clave_respaldo")
CLAVE_SEMILLA = "semilla_enlace"


def semilla(crear=False):
    datos = instancia.leer() or {}
    if CLAVE_SEMILLA in datos:
        return bytes.fromhex(datos[CLAVE_SEMILLA])
    if not crear:
        return None
    nueva = secrets.token_bytes(cifrado.LARGO_LLAVE)
    instancia.carpeta().mkdir(parents=True, exist_ok=True)
    instancia.reemplazar({**datos, CLAVE_SEMILLA: nueva.hex()})
    return nueva


@functools.lru_cache(maxsize=2)
def _equipo_de(semilla_hex):
    return cifrado.Equipo(bytes.fromhex(semilla_hex))


def equipo(crear=False):
    valor = semilla(crear)
    return None if valor is None else _equipo_de(valor.hex())


def guardar_secretos(secretos):
    instancia.reemplazar({**(instancia.leer() or {}), **{nombre: secretos[nombre] for nombre in SECRETOS_COMPARTIDOS}})
    for nombre in SECRETOS_COMPARTIDOS:
        setattr(settings, nombre.upper(), bytes.fromhex(secretos[nombre]))


def recifrar_locales(vieja, nueva):
    from actualizaciones.models import Configuracion
    from actualizaciones.servicios import CONTEXTO_CLAVE
    from configuracion.models import AvanceAsistente
    from licencias.models import Instalacion
    from licencias.servicios import CONTEXTO_LLAVE

    def recifrar(ficha, etiqueta, contexto):
        claro = sobre.descifrar_texto(sobre.derivar(vieja, etiqueta), ficha, contexto)
        return sobre.cifrar_texto(sobre.derivar(nueva, etiqueta), claro, contexto)

    with transaction.atomic():
        for fila in Instalacion.objects.all():
            fila.llave_cifrada = recifrar(fila.llave_cifrada, "licencias", CONTEXTO_LLAVE)
            fila.save(update_fields=["llave_cifrada"])
        for fila in Configuracion.objects.exclude(clave_cifrada=""):
            fila.clave_cifrada = recifrar(fila.clave_cifrada, "actualizaciones", CONTEXTO_CLAVE)
            fila.save(update_fields=["clave_cifrada"])
        AvanceAsistente.objects.all().delete()
