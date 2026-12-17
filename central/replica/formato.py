import hashlib
import struct
from dataclasses import dataclass

MAGIA_ENTRADA = b"ARIE"
MAGIA_FOTO = b"ARIF"
VERSION = 1
GENESIS, DATOS, ALTA, BAJA, CONTROL = 1, 2, 3, 4, 5
TIPOS = (GENESIS, DATOS, ALTA, BAJA, CONTROL)
LARGO_FIRMA = 64
PREVIO_INICIAL = bytes(32)
MAXIMO_CUERPO = 16 * 1024 * 1024
ENCABEZADO = struct.Struct(">4sBB16sIQ32s16s8s32sII")
ENCABEZADO_FOTO = struct.Struct(">4sB16sIQ32s16s32sQ")


class ErrorEntrada(ValueError):
    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Encabezado:
    tipo: int
    negocio: bytes
    epoca: int
    seq: int
    previo: bytes
    equipo: bytes
    esquema: bytes
    sal: bytes
    largo_anexo: int
    largo_cuerpo: int


def huella(datos):
    return hashlib.sha256(datos).digest()


def leer_encabezado(entrada):
    if len(entrada) < ENCABEZADO.size + 16 + LARGO_FIRMA:
        raise ErrorEntrada("entrada_corta")
    magia, version, tipo, *campos, largo_anexo, largo_cuerpo = ENCABEZADO.unpack_from(
        entrada
    )
    if magia != MAGIA_ENTRADA or version != VERSION or tipo not in TIPOS:
        raise ErrorEntrada("formato_desconocido")
    if (
        largo_cuerpo < 16
        or largo_cuerpo > MAXIMO_CUERPO
        or ENCABEZADO.size + largo_anexo + largo_cuerpo + LARGO_FIRMA != len(entrada)
    ):
        raise ErrorEntrada("largo_invalido")
    return Encabezado(tipo, *campos, largo_anexo, largo_cuerpo)


def empieza_como_foto(foto):
    return foto[: len(MAGIA_FOTO)] == MAGIA_FOTO


def seq_de_foto(foto):
    if len(foto) < ENCABEZADO_FOTO.size or not empieza_como_foto(foto):
        raise ErrorEntrada("foto_corta")
    return ENCABEZADO_FOTO.unpack_from(foto)[4]
