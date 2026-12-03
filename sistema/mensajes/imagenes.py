from caja import comprobantes
from caja.models import ComprobanteRetiro
from configuracion.marca import reducir

LIMITE = 1_500_000
LADO_MAXIMO = 2000
TIPOS = (ComprobanteRetiro.JPEG, ComprobanteRetiro.PNG)
MUY_GRANDE = "La imagen pasa de 1.5 MB."
NO_ES_IMAGEN = "Sube una imagen PNG o JPEG."


class ImagenInvalida(ValueError):
    pass


def leer_subida(archivo):
    contenido = archivo.read(LIMITE + 1)
    if len(contenido) > LIMITE:
        raise ImagenInvalida(MUY_GRANDE)
    return contenido


def preparar(contenido):
    if len(contenido) > LIMITE:
        raise ImagenInvalida(MUY_GRANDE)
    try:
        if comprobantes.tipo_de(contenido) not in TIPOS:
            raise ImagenInvalida(NO_ES_IMAGEN)
        tipo, limpio = comprobantes.preparar(contenido)
    except comprobantes.ComprobanteInvalido as error:
        raise ImagenInvalida(NO_ES_IMAGEN) from error
    limpio = reducir(tipo, limpio, LADO_MAXIMO)
    if len(limpio) > LIMITE:
        raise ImagenInvalida(MUY_GRANDE)
    return tipo, limpio
