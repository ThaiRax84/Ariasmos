import math
import secrets
import threading
import time
from dataclasses import dataclass

from .fila import AJENO, PROPIO, Fila, Peticion

reloj = time.monotonic


class Ocupado(Exception):
    pass


@dataclass(frozen=True)
class Limites:
    plazo: int
    espera: int
    maximo: int
    por_equipo: int


class _Enlace:
    def __init__(self):
        self.condicion = threading.Condition()
        self.fila = Fila(lambda: secrets.token_hex(16))


_candado = threading.Lock()
_enlaces = {}
_esperando = 0


def _de(enlace):
    with _candado:
        if enlace not in _enlaces:
            _enlaces[enlace] = _Enlace()
        return _enlaces[enlace]


def _entrar_a_esperar(maximo, reemplaza):
    global _esperando
    with _candado:
        if _esperando >= maximo and not reemplaza:
            return False
        _esperando += 1
        return True


def _dejar_de_esperar():
    global _esperando
    with _candado:
        _esperando -= 1


def pedir(enlace, instalacion, ficha, limites):
    e, peticion = _de(enlace), Peticion(instalacion, ficha)
    with e.condicion:
        vez = e.fila.pedir(peticion, reloj(), limites.por_equipo, limites.plazo)
        if vez is None:
            raise Ocupado("cupo_del_equipo")
        e.condicion.notify_all()
        turno = e.fila.turno_de(peticion, reloj())
        if turno is not None:
            return turno
        if not _entrar_a_esperar(limites.maximo, reemplaza=vez > 1):
            e.fila.retirar(peticion, reloj())
            raise Ocupado("cupo_de_central")
        try:
            return _esperar(e, peticion, vez, limites.espera)
        finally:
            _dejar_de_esperar()
            e.condicion.notify_all()


def _esperar(e, peticion, vez, espera):
    limite = reloj() + espera
    while True:
        ahora = reloj()
        turno = e.fila.turno_de(peticion, ahora)
        if turno is not None:
            return turno
        if not e.fila.vigente(peticion, vez):
            raise Ocupado("reemplazada")
        if ahora >= limite:
            e.fila.retirar(peticion, ahora)
            raise Ocupado("espera")
        vence = e.fila.turno.vence if e.fila.turno is not None else math.inf
        e.condicion.wait(min(limite, vence) - ahora)


def soltar(enlace, token):
    e = _de(enlace)
    with e.condicion:
        e.fila.soltar(token, reloj())
        e.condicion.notify_all()


def anexando(enlace, token, anexar):
    """`anexar(permitido)` corre con la fila cerrada: juicio, comparar y cambiar y traspaso son un solo paso."""
    e = _de(enlace)
    with e.condicion:
        juicio = e.fila.juicio(token, reloj())
        resultado = anexar(juicio != AJENO)
        if juicio == PROPIO and resultado["estado"] in ("aceptada", "ya_estaba"):
            e.fila.consumir(reloj())
            e.condicion.notify_all()
        return resultado


def quitar(enlace, instalacion):
    e = _de(enlace)
    with e.condicion:
        e.fila.quitar(instalacion, reloj())
        e.condicion.notify_all()
