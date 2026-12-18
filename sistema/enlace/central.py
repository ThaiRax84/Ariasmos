import base64
import binascii
import struct
from datetime import datetime, timezone
from typing import NamedTuple

from nucleo import cifrado_enlace as cifrado

PAGINA = 500
LIMITE_ENTRADAS = 8 * 1024 * 1024
LIMITE_FOTO = 96 * 1024 * 1024
LIMITE_ARCHIVO = 10 * 1024 * 1024
RECHAZOS = (403, 404, 409)


class SinRespuesta(Exception):
    pass


class Ocupado(Exception):
    pass


class Turno(NamedTuple):
    token: str
    cabeza: int
    plazo: int


class RechazoCentral(Exception):
    def __init__(self, estado, causa=""):
        super().__init__(f"Central rechazó la petición ({estado}).")
        self.estado = estado
        self.causa = causa


def _b64(texto):
    try:
        return base64.b64decode(texto, validate=True)
    except (binascii.Error, ValueError, TypeError) as error:
        raise cifrado.ErrorEntrada("largo_invalido") from error


def _opcional(respuesta, campo):
    texto = respuesta.get(campo)
    return None if texto is None else _b64(texto)


class Central:
    def _pedir(self, nombre, datos, adjunto=None, limite=None):
        from licencias import servicios

        estado, respuesta = servicios.pedir(f"/v1/enlace/{nombre}", f"enlace_{nombre}", datos, adjunto, limite)
        if estado in RECHAZOS:
            raise RechazoCentral(estado, nombre)
        if estado != 200:
            raise SinRespuesta(f"Central contestó {estado}.")
        return respuesta

    def crear(self, genesis, foto):
        self._pedir("crear", {}, struct.pack(">I", len(genesis)) + genesis + foto)

    def anexar(self, entrada, turno=None):
        respuesta = self._pedir("anexar", {} if turno is None else {"turno": turno}, entrada)
        return {"estado": respuesta["estado"], "seq": respuesta["seq"]}

    def turno(self, ficha):
        respuesta = self._pedir("turno", {"ficha": ficha})
        if respuesta["estado"] == "ocupado":
            raise Ocupado()
        return Turno(respuesta["turno"], respuesta["cabeza"], respuesta["plazo"])

    def soltar(self, token):
        self._pedir("turno_soltar", {"turno": token})

    def entradas(self, desde):
        todas = []
        while True:
            respuesta = self._pedir("entradas", {"desde": desde, "limite": PAGINA}, limite=LIMITE_ENTRADAS)
            pagina = [_b64(texto) for texto in respuesta["entradas"]]
            todas += pagina
            desde += len(pagina)
            if not pagina or desde > respuesta["cabeza"]:
                return todas

    def subir_foto(self, seq, foto):
        self._pedir("foto_subir", {"seq": seq}, foto)

    def ultima_foto(self, hasta):
        respuesta = self._pedir("foto", {"hasta": hasta}, limite=LIMITE_FOTO)
        foto = _opcional(respuesta, "foto")
        return None if foto is None else (respuesta["seq"], foto)

    def subir_archivo(self, id_hex, sobre):
        self._pedir("archivo_subir", {"id": id_hex}, sobre)

    def bajar_archivo(self, id_hex):
        return _opcional(self._pedir("archivo", {"id": id_hex}, limite=LIMITE_ARCHIVO), "archivo")

    def abrir_buzon(self, buzon_hex):
        vence = self._pedir("buzon_abrir", {"buzon": buzon_hex})["vence"]
        return datetime.strptime(vence, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

    def solicitar(self, buzon_hex, solicitud):
        self._pedir("solicitar", {"buzon": buzon_hex}, solicitud)

    def leer_solicitud(self, buzon_hex):
        respuesta = self._pedir("buzon_leer", {"buzon": buzon_hex})
        solicitud = _opcional(respuesta, "solicitud")
        return None if solicitud is None else (solicitud, respuesta["instalacion"])

    def responder(self, buzon_hex, respuesta):
        self._pedir("responder", {"buzon": buzon_hex}, respuesta)

    def respuesta(self, buzon_hex):
        return _opcional(self._pedir("respuesta", {"buzon": buzon_hex}), "respuesta")

    def cerrar_buzon(self, buzon_hex):
        self._pedir("buzon_cerrar", {"buzon": buzon_hex})

    def quitar(self, instalacion_hex):
        self._pedir("quitar", {"instalacion": instalacion_hex})
