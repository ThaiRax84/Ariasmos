import threading

from django.db import connection
from django.utils import timezone

from .models import ESPERANDO, Comprobante


def programar(c):
    if c.proxima_consulta is None:
        return
    espera = max((c.proxima_consulta - timezone.now()).total_seconds(), 0)
    temporizador = threading.Timer(espera, _despertar)
    temporizador.daemon = True
    temporizador.start()


def _despertar():
    try:
        vencidos(timezone.now())
    finally:
        connection.close()


def vencidos(ahora):
    from . import servicios

    debidos = Comprobante.objects.filter(estado=ESPERANDO, proxima_consulta__lte=ahora).order_by("proxima_consulta", "id")
    return [servicios.comprobar(c) for c in debidos]


def programar_pendientes():
    for c in Comprobante.objects.filter(estado=ESPERANDO, proxima_consulta__isnull=False):
        programar(c)
