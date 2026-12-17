import logging
import os

from nucleo import cifrado_enlace as cifrado

from . import motor
from .central import RechazoCentral, SinRespuesta

logger = logging.getLogger(__name__)


def al_guardar(nombre, contenido):
    from .models import Archivo

    est = motor.estado()
    epoca = est.epoca
    identificador, sobre = cifrado.cifrar_archivo(motor.llave_de_epoca(epoca), bytes(est.negocio), epoca, contenido)
    try:
        motor.central.subir_archivo(identificador.hex(), sobre)
    except (SinRespuesta, RechazoCentral) as error:
        raise motor.SinCentral() from error
    Archivo.objects.create(nombre=nombre, epoca=epoca, identificador=identificador.hex())


def _bajar(fila):
    est = motor.estado()
    sobre = motor.central.bajar_archivo(fila.identificador)
    if sobre is None:
        raise cifrado.ErrorEntrada("archivo_no_corresponde")
    return cifrado.abrir_archivo(lambda epoca, _: motor.llave_de_epoca(epoca), bytes(est.negocio), bytes.fromhex(fila.identificador), sobre)


def traer(nombre, ruta):
    from caja.comprobantes import ArchivoEnOtraComputadora

    from .models import Archivo

    fila = Archivo.objects.filter(nombre=nombre).first()
    if fila is None:
        return
    try:
        contenido = _bajar(fila)
    except (SinRespuesta, RechazoCentral, cifrado.ErrorEntrada) as error:
        raise ArchivoEnOtraComputadora(nombre) from error
    try:
        descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return
    with os.fdopen(descriptor, "wb") as salida:
        salida.write(contenido)
        salida.flush()
        os.fsync(salida.fileno())


def traer_faltantes():
    from caja import comprobantes

    for nombre, _ in comprobantes.todos():
        try:
            comprobantes.ruta_de(nombre)
        except (comprobantes.ArchivoEnOtraComputadora, comprobantes.ComprobanteInvalido):
            logger.warning("No se pudo traer el archivo %s", nombre)
