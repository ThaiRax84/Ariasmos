from django.contrib import messages

from auditoria.servicios import registrar
from cuentas import servicios as cuentas

from . import servicios
from .textos import AVISOS, FRENO


AMBITO = "intentos-licencia"


def frenada(request):
    if cuentas.limite_intentos_superado(request, AMBITO):
        registrar("licencia_activacion_limitada", request=request)
        messages.error(request, FRENO)
        return True
    cuentas.contar_intento(request, AMBITO)
    return False


def activar(request, codigo):
    resultado = servicios.activar(codigo)
    registrar("licencia_activacion", datos={"resultado": resultado}, request=request)
    request.situacion_licencia = servicios.situacion()
    if resultado in AVISOS:
        nivel = messages.WARNING if resultado == "pago_pendiente" else messages.ERROR
        messages.add_message(request, nivel, AVISOS[resultado])
    return resultado
