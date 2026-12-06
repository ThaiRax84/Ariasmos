import base64
import json
import secrets

from django.urls import reverse

from auditoria.models import Evento
from cuentas.models import Dispositivo
from cuentas.servicios import hash_credencial
from nucleo.licencia import firmar
from pruebas.conftest import equipo_aprobado
from selladas.licencia_autenticador.ayudas import documento_licencia

# Texto exacto del contrato 1.0.1 (sección 3).
MENSAJE = "Tu licencia permite {n} computadoras y ya están todas en uso. Quita una en Equipos o pide que te amplíen la licencia."
MENSAJE_UNA = "Tu licencia permite 1 computadora y ya está en uso. Quita una en Equipos o pide que te amplíen la licencia."
RUTA_APROBAR = "dispositivo_aprobar"  # cuentas/urls.py; permiso aprobar_dispositivos con reingreso


def mensaje(n):
    return MENSAJE_UNA if n == 1 else MENSAJE.format(n=n)


def carga_de(documento):
    return json.loads(base64.b64decode(documento["carga"]))


def licencia_con(privada, modulos, dias=365):
    """Licencia firmada para esta instalación con los módulos dados (la ayuda sellada de siempre, re-firmada con otros módulos)."""
    from licencias import servicios

    documento = documento_licencia(privada, servicios.instalacion().huella, dias=dias)
    carga = carga_de(documento)
    carga["modulos"] = list(modulos)
    return firmar(carga, privada)


def instalar(privada, modulos, dias=365):
    from licencias import servicios

    documento = licencia_con(privada, modulos, dias)
    situacion = servicios.instalar(documento)
    assert situacion.estado == "vigente", situacion
    return documento


def aprobados():
    return Dispositivo.objects.filter(estado=Dispositivo.APROBADO).count()


def llenar_hasta(n):
    """Deja exactamente n computadoras aprobadas (cuenta las que ya puso cada cliente de prueba)."""
    while aprobados() < n:
        equipo_aprobado()
    assert aprobados() == n
    return n


def pendiente(codigo=None):
    return Dispositivo.objects.create(
        hash_credencial=hash_credencial(secrets.token_urlsafe(32)),
        codigo=codigo or "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(6)),
    )


def eventos_de_aprobacion(dispositivo):
    return Evento.objects.filter(accion="dispositivo_aprobado", objeto_id=str(dispositivo.pk)).count()


def intentar_aprobar(dispositivo, usuario, nombre="Equipo nuevo"):
    """Llama al servicio y devuelve la excepción que levante (o None si aprobó)."""
    from cuentas import servicios

    try:
        servicios.aprobar_dispositivo(dispositivo, usuario, nombre)
    except Exception as error:  # se revisa el tipo afuera: hoy no existe CupoDeEquipos
        return error
    return None


def es_cupo(error):
    from cuentas import servicios

    tipo = getattr(servicios, "CupoDeEquipos", None)
    assert tipo is not None, "Falta cuentas.servicios.CupoDeEquipos del contrato"
    return isinstance(error, tipo)


def sigue_pendiente(dispositivo, nombre_antes=""):
    fresco = Dispositivo.objects.get(pk=dispositivo.pk)
    return fresco.estado == Dispositivo.PENDIENTE and fresco.nombre == nombre_antes and fresco.aprobado_en is None and eventos_de_aprobacion(dispositivo) == 0


def aprobar_por_pantalla(c, dispositivo, nombre="Caja 3"):
    return c.post(reverse(RUTA_APROBAR, args=[dispositivo.pk]), {"nombre": nombre}, follow=True)
