from urllib.parse import quote

from configuracion.models import parametro
from nucleo import telefono

LARGO_MAXIMO_CODIFICADO = 4000
LARGO_MAXIMO_PLANTILLA = 3000
DIGITOS_DEL_ENLACE = (8, 15)
BASES = {"app": "whatsapp://send", "web": "https://web.whatsapp.com/send"}
DEMASIADO_LARGO = "El mensaje es demasiado largo para abrirse en WhatsApp. Acórtalo."


class TelefonoNoValido(ValueError):
    pass


def cabe_en_una_plantilla(texto):
    return len(quote(texto, safe="")) <= LARGO_MAXIMO_PLANTILLA


def crear(numero, texto, modo):
    if modo not in BASES:
        raise ValueError("El modo de WhatsApp no es válido.")
    try:
        digitos = telefono.normalizar(
            numero,
            str(parametro("prefijo_pais_telefono")),
            parametro("digitos_telefono_nacional"),
        )
    except telefono.TelefonoInvalido as error:
        raise TelefonoNoValido(str(error)) from error
    minimo, maximo = DIGITOS_DEL_ENLACE
    if not minimo <= len(digitos) <= maximo:
        raise TelefonoNoValido(f"El teléfono debe tener de {minimo} a {maximo} dígitos.")
    codificado = quote(texto, safe="")
    if len(codificado) > LARGO_MAXIMO_CODIFICADO:
        raise ValueError(DEMASIADO_LARGO)
    return f"{BASES[modo]}?phone={digitos}&text={codificado}"
