import json
import logging
import threading

from django.db import connection
from licencias import cliente, servicios

from nucleo import cifrado_enlace as cifrado

from . import motor, textos
from .central import RechazoCentral, SinRespuesta

logger = logging.getLogger(__name__)

RUTA = "/v1/enlace/avisos"
TIEMPO_DE_LECTURA = 75
_cerrojo = threading.Lock()
_hilo = None
_propietario = False


def _abrir():
    return cliente.abrir_flujo(RUTA, servicios.cuerpo_firmado("enlace_avisos", {}), TIEMPO_DE_LECTURA)


def _marcar_conexion(conectado):
    from .models import Estado

    Estado.objects.filter(pk=1).update(conectado=conectado)


def _atender(n):
    from .models import Estado

    est = Estado.objects.get(pk=1)
    Estado.objects.filter(pk=1).update(seq_central=n, conectado=True)
    if n > est.seq or est.pendiente:
        try:
            motor.resolver_pendiente()
            motor.alcanzar()
        except (motor.ErrorEnlace, cifrado.ErrorEntrada, SinRespuesta, RechazoCentral):
            logger.exception("No se pudo alcanzar a Central tras un aviso")
    connection.close()


def _recibir(aviso):
    if aviso.get("fuera"):
        motor.detener("fuera", textos.FUERA)
        connection.close()
    else:
        _atender(aviso["seq"])


def _leer(flujo):
    recibio = False
    try:
        for renglon in flujo:
            recibio = True
            texto = renglon.decode("utf-8").strip()
            if texto.startswith("data:"):
                _recibir(json.loads(texto[5:]))
    except (OSError, ValueError, KeyError):
        logger.warning("Se cortó la conexión de avisos con Central", exc_info=True)
    finally:
        flujo.close()
    return recibio


def _mantener(flujo):
    try:
        while flujo is not None:
            recibio = _leer(flujo)
            flujo = None
            if recibio and not motor.estado().detenido:
                flujo = _reabrir()
    finally:
        _marcar_conexion(False)
        connection.close()


def _reabrir():
    try:
        return _abrir()
    except cliente.SinConexion:
        return None


def asegurar():
    global _hilo
    if not _propietario:
        return motor.estado().conectado
    with _cerrojo:
        if _hilo is not None and _hilo.is_alive():
            return True
        flujo = _reabrir()
        if flujo is None:
            _marcar_conexion(False)
            return False
        _hilo = threading.Thread(target=_mantener, args=(flujo,), daemon=True)
        _hilo.start()
        return True


def reclamar():
    global _propietario
    _propietario = True


def iniciar():
    reclamar()
    try:
        motor.anunciar_version()
    except (motor.ErrorEnlace, SinRespuesta, RechazoCentral):
        logger.exception("No se pudo anunciar la versión a las demás computadoras")
    return asegurar()
