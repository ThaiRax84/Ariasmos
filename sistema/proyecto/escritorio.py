import re

from nucleo import marca

from .version import actual

AGENTE = re.compile(r"\bAriasmos/(\d{1,5})\.(\d{1,5})\.(\d{1,5}) (principal|adicional)\b")


def _numeros(texto):
    try:
        return tuple(int(parte) for parte in texto.split("."))
    except ValueError:
        return None


def _nombre():
    return {"nombre": marca.NOMBRE, "secundario": marca.NOMBRE_SECUNDARIO, "nombre_mayusculas": marca.NOMBRE.upper()}


def programa(request):
    encontrado = AGENTE.search(request.META.get("HTTP_USER_AGENT", "")[:1024])
    if encontrado is None:
        return {"programa": _nombre()}
    version = tuple(int(n) for n in encontrado.groups()[:3])
    servidor = _numeros(actual())
    return {
        "programa": {
            **_nombre(),
            "version": ".".join(str(n) for n in version),
            "modo": encontrado.group(4),
            "viejo": servidor is not None and version < servidor,
        }
    }
