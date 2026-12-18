import json
import threading
from dataclasses import dataclass, field

ESPERA_MANTENIMIENTO = 25
LINEA_MANTENIMIENTO = ": \n\n"
EVENTO_FUERA = f"data: {json.dumps({'fuera': True})}\n\n"

_candado = threading.Lock()
_canales = {}
_conexiones = {}


@dataclass
class Canal:
    condicion: threading.Condition = field(default_factory=threading.Condition)
    seq: int = 0


@dataclass
class Conexion:
    clave: tuple
    canal: Canal
    reemplazada: bool = False
    expulsada: bool = False


def _canal(enlace):
    return _canales.setdefault(enlace, Canal())


def publicar(enlace, seq):
    with _candado:
        canal = _canal(enlace)
    with canal.condicion:
        canal.seq = max(canal.seq, seq)
        canal.condicion.notify_all()


def _terminar(conexion, expulsada=False):
    with conexion.canal.condicion:
        conexion.reemplazada = True
        conexion.expulsada = expulsada
        conexion.canal.condicion.notify_all()


def abrir(enlace, instalacion, maximo):
    clave = (enlace, instalacion)
    with _candado:
        anterior = _conexiones.get(clave)
        if anterior is None and len(_conexiones) >= maximo:
            return None
        conexion = Conexion(clave, _canal(enlace))
        _conexiones[clave] = conexion
    if anterior is not None:
        _terminar(anterior)
    return conexion


def expulsar(enlace, instalacion):
    with _candado:
        conexion = _conexiones.pop((enlace, instalacion), None)
    if conexion is not None:
        _terminar(conexion, expulsada=True)


def _liberar(conexion):
    with _candado:
        if _conexiones.get(conexion.clave) is conexion:
            del _conexiones[conexion.clave]


def _evento(seq):
    return f"data: {json.dumps({'seq': seq})}\n\n"


def flujo(conexion, seq):
    canal = conexion.canal
    try:
        yield _evento(seq)
        while True:
            with canal.condicion:
                canal.condicion.wait_for(
                    lambda: conexion.reemplazada or canal.seq > seq,
                    ESPERA_MANTENIMIENTO,
                )
                terminada, expulsada, nueva = conexion.reemplazada, conexion.expulsada, canal.seq
            if terminada:
                if expulsada:
                    yield EVENTO_FUERA
                return
            if nueva > seq:
                seq = nueva
                yield _evento(seq)
            else:
                yield LINEA_MANTENIMIENTO
    finally:
        _liberar(conexion)
