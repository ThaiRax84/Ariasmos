"""Computadora del programa para las selladas del turno.

Es la computadora de `pruebas/enlace/nodo.py` (contra la Central real) más:
- una bitácora de cada petición firmada a Central (ruta, si llevaba turno, huella del adjunto, respuesta);
- fallas de red armadas a mano: «cortar» (Central aceptó, la respuesta se pierde) y «demorar» (la petición queda en el camino y la prueba la entrega después);
- órdenes de protocolo crudo (`/v1/enlace/turno`, `turno_soltar`, `anexar` con o sin turno) por la misma firma del programa.
Las fallas se cuelgan de `licencias.servicios._pedir_firmado` y `licencias.cliente.enviar`, que el turno no cambia.
"""
import hashlib
import io
import json
import os
import sys
import threading
import time
import traceback

RAIZ = os.environ["ARIES_REPO"]
sys.path[:0] = [RAIZ, os.path.join(RAIZ, "sistema")]

_entrada = sys.stdin
sys.stdin = io.StringIO("")
# Al importarse prepara Django y la Central real; su ciclo de órdenes lee una entrada vacía y termina.
from pruebas.enlace import nodo as base

sys.stdin = _entrada

from enlace import llaves, motor
from licencias import cliente
from licencias import servicios as licencias
from nucleo import cifrado_enlace as cifrado
from proyecto import version

# El nodo base envuelve `anexar` con una firma de un solo argumento; aquí se cuenta en la bitácora.
vars(motor.central).pop("anexar", None)

ANEXAR = "/v1/enlace/anexar"
TURNO = "/v1/enlace/turno"
SOLTAR = "/v1/enlace/turno_soltar"
BITACORA = []
ARMADO = {"cortar_con_turno": 0, "demorar": 0, "choque": 0}
DEMORADAS = []
EJECUCIONES = {}
_hilo = threading.local()
_pedir_firmado_original = licencias._pedir_firmado
_enviar_original = cliente.enviar


def _huella(adjunto):
    return None if adjunto is None else hashlib.sha256(adjunto).hexdigest()


def _pedir_firmado(ruta, accion, datos, adjunto=None, limite=None):
    registro = {"ruta": ruta, "accion": accion, "turno": (datos or {}).get("turno"), "ficha": (datos or {}).get("ficha"), "adjunto": _huella(adjunto), "momento": time.monotonic()}
    BITACORA.append(registro)
    if ruta == ANEXAR and ARMADO["demorar"]:
        ARMADO["demorar"] -= 1
        _hilo.demorar = True
    try:
        estado, respuesta = _pedir_firmado_original(ruta, accion, datos, adjunto, limite)
    finally:
        _hilo.demorar = False
    registro.update(http=estado, estado=respuesta.get("estado"), seq=respuesta.get("seq"))
    if ruta == ANEXAR and registro["turno"] and estado == 200 and ARMADO["cortar_con_turno"]:
        ARMADO["cortar_con_turno"] -= 1
        registro["cortada"] = True
        return 0, {}
    return estado, respuesta


def _enviar(ruta, cuerpo, **opciones):
    if getattr(_hilo, "demorar", False):
        _hilo.demorar = False
        DEMORADAS.append({"ruta": ruta, "cuerpo": cuerpo})
        raise cliente.SinConexion("Petición demorada en el camino por la prueba.")
    return _enviar_original(ruta, cuerpo, **opciones)


licencias._pedir_firmado = _pedir_firmado
cliente.enviar = _enviar


def sellar_vacia():
    est = motor.estado()
    claro = motor.empaquetar_sentencias({"s": [], "c": 0, "v": version.actual()})
    return cifrado.sellar_entrada(cifrado.DATOS, bytes(est.negocio), est.epoca, motor.llave_de_epoca(est.epoca), est.seq + 1, bytes(est.cabeza), llaves.equipo(), motor.esquema_local(), claro)


def crudo(ruta, accion, datos, adjunto=None):
    estado, respuesta = licencias.pedir(ruta, accion, datos, adjunto)
    return {"http": estado, "respuesta": {k: v for k, v in respuesta.items() if k != "acuse"}}


def _choque():
    """Otra escritura llega a Central sobre la misma base mientras esta ejecuta su primer intento."""
    hecho = crudo(ANEXAR, "enlace_anexar", {}, sellar_vacia())
    assert hecho["http"] == 200, hecho


def cobro_contado(orden):
    from caja.servicios import turno_abierto
    from cobros import libro
    from cobros.models import Pago
    from pruebas.libro_ayudas import cobro_en_piezas
    from titulares.models import Titular

    op, _ = base.personas()
    clave = orden["id"]

    def hacer():
        EJECUCIONES[clave] = EJECUCIONES.get(clave, 0) + 1
        titular = Titular.objects.get(nombre=orden["nombre"])
        pk = libro.registrar_pago(titular, orden["importe"], Pago.EFECTIVO, op, turno=turno_abierto(op), piezas=cobro_en_piezas(orden["importe"])).pk
        if EJECUCIONES[clave] == 1 and ARMADO["choque"]:
            ARMADO["choque"] -= 1
            _choque()
        if orden.get("lento"):
            time.sleep(orden["lento"])
        return pk

    pk = motor.escribir(hacer)
    return {"pk": pk, "ejecuciones": EJECUCIONES[clave]}


def armar(orden):
    for clave in ARMADO:
        ARMADO[clave] = orden.get(clave, ARMADO[clave])
    return dict(ARMADO)


def demoradas(_):
    copia = list(DEMORADAS)
    DEMORADAS.clear()
    return copia


ORDENES = {
    "cobro_contado": cobro_contado,
    "armar": armar,
    "demoradas": demoradas,
    "bitacora": lambda _: BITACORA,
    "ejecuciones": lambda orden: EJECUCIONES.get(orden["id"], 0),
    "sellar_vacia": lambda _: sellar_vacia().hex(),
    "pedir_turno": lambda orden: crudo(TURNO, "enlace_turno", {"ficha": orden["ficha"]}),
    "soltar_turno": lambda orden: crudo(SOLTAR, "enlace_turno_soltar", {"turno": orden["turno"]}),
    "anexar_crudo": lambda orden: crudo(ANEXAR, "enlace_anexar", {"turno": orden["turno"]} if orden.get("turno") else {}, bytes.fromhex(orden["entrada"])),
}


def ejecutar(orden):
    if orden["orden"] in ORDENES:
        return ORDENES[orden["orden"]](orden)
    return base.ejecutar(orden)


for linea in sys.stdin:
    try:
        respuesta = {"ok": True, "valor": ejecutar(json.loads(linea))}
    except Exception as error:
        respuesta = {"ok": False, "error": type(error).__name__, "mensaje": str(error)[:300], "traza": traceback.format_exc()[-1500:]}
    sys.stdout.write(json.dumps(respuesta) + "\n")
    sys.stdout.flush()
