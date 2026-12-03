from django.contrib import messages

from auditoria.servicios import registrar
from cuentas import servicios as cuentas

from . import servicios
from .textos import AVISOS, FRENO


AMBITO = "intentos-licencia"


def frenada(request, con_permiso):
    if cuentas.limite_intentos_superado(request, AMBITO) or (con_permiso and cuentas.limite_instalacion_superado(AMBITO)):
        registrar("licencia_activacion_limitada", request=request)
        messages.error(request, FRENO)
        return True
    cuentas.contar_intento(request, AMBITO)
    if con_permiso:
        cuentas.contar_intento_instalacion(AMBITO)
    return False


def activar(request, codigo):
    resultado = servicios.activar(codigo)
    registrar("licencia_activacion", datos={"resultado": resultado}, request=request)
    servicios.olvidar_situacion_de_banda()
    request.situacion_licencia = servicios.situacion()
    if resultado in AVISOS:
        nivel = messages.WARNING if resultado == "pago_pendiente" else messages.ERROR
        messages.add_message(request, nivel, AVISOS[resultado])
    return resultado
