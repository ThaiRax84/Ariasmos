from urllib.parse import quote

from configuracion.models import parametro
from nucleo import telefono

LARGO_MAXIMO_CODIFICADO = 4000
BASES = {"app": "whatsapp://send", "web": "https://web.whatsapp.com/send"}


def crear(numero, texto, modo):
    if modo not in BASES:
        raise ValueError("El modo de WhatsApp no es válido.")
    digitos = telefono.normalizar(
        numero, str(parametro("prefijo_pais_telefono")), parametro("digitos_telefono_nacional")
    )
    codificado = quote(texto, safe="")
    if len(codificado) > LARGO_MAXIMO_CODIFICADO:
        raise ValueError("El mensaje es demasiado largo para el enlace.")
    return f"{BASES[modo]}?phone={digitos}&text={codificado}"
