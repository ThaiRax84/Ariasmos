import logging
import threading

from django.db import connection
from django.utils import timezone

from enlace import motor

from .models import ESPERANDO, Comprobante

logger = logging.getLogger(__name__)


def programar(c):
    if c.proxima_consulta is None:
        return
    espera = max((c.proxima_consulta - timezone.now()).total_seconds(), 0)
    temporizador = threading.Timer(espera, _despertar)
    temporizador.daemon = True
    temporizador.start()


def _despertar():
    try:
        motor.tarea(vencidos, timezone.now())
    except motor.ErrorEnlace:
        logger.exception("No se pudo revisar las transferencias por reflejarse con los datos compartidos")
    except Exception:
        logger.exception("Falló la revisión de transferencias por reflejarse")
    finally:
        connection.close()


def vencidos(ahora):
    from . import servicios

    debidos = Comprobante.objects.filter(estado=ESPERANDO, proxima_consulta__lte=ahora).order_by("proxima_consulta", "id")
    resultados = []
    for c in debidos:
        try:
            resultados.append(servicios.comprobar(c))
        except Exception:
            logger.exception("Falló la comprobación de la transferencia %s", c.pk)
            resultados.append(servicios.tras_fallo(c, ahora))
    return resultados


def programar_pendientes():
    for c in Comprobante.objects.filter(estado=ESPERANDO, proxima_consulta__isnull=False):
        programar(c)
