import http.client
import json
import ssl
import urllib.error
import urllib.request

from django.conf import settings

from nucleo.licencia import momento_de

TIEMPO_LIMITE = 15
TIEMPO_LIMITE_HORA = 5
LIMITE_RESPUESTA = 64 * 1024


class SinConexion(Exception):
    pass


# Una redirección podría llevar la petición firmada a una dirección sin https.
class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *argumentos, **opciones):
        return None


def central():
    return settings.CENTRAL_URL or settings.FABRICA.get("central", "")


def _direccion(ruta):
    base = central()
    if not isinstance(base, str) or not base.startswith("https://"):
        raise SinConexion("No hay una dirección segura de Central configurada.")
    return base.rstrip("/") + ruta


def _abridor():
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        _SinRedireccion,
    )


def _pedir(peticion, tiempo, limite=LIMITE_RESPUESTA):
    try:
        with _abridor().open(peticion, timeout=tiempo) as respuesta:
            estado, crudos = respuesta.status, respuesta.read(limite + 1)
    except urllib.error.HTTPError as error:
        error.close()
        return error.code, {}
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise SinConexion(str(error))
    if len(crudos) > limite:
        raise SinConexion("La respuesta de Central es demasiado grande.")
    try:
        datos = json.loads(crudos.decode("utf-8"))
    except (ValueError, RecursionError):
        raise SinConexion("La respuesta de Central no se entiende.")
    if not isinstance(datos, dict):
        raise SinConexion("La respuesta de Central no se entiende.")
    return estado, datos


def _peticion(ruta, cuerpo, aceptar):
    return urllib.request.Request(
        _direccion(ruta),
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": aceptar},
        method="POST",
    )


def enviar(ruta, cuerpo, limite=LIMITE_RESPUESTA):
    return _pedir(_peticion(ruta, cuerpo, "application/json"), TIEMPO_LIMITE, limite)


def abrir_flujo(ruta, cuerpo, tiempo):
    try:
        return _abridor().open(_peticion(ruta, cuerpo, "text/event-stream"), timeout=tiempo)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise SinConexion(str(error))


def hora_central():
    try:
        peticion = urllib.request.Request(
            _direccion("/v1/salud"),
            headers={"Accept": "application/json"},
            method="GET",
        )
        estado, datos = _pedir(peticion, TIEMPO_LIMITE_HORA)
        return momento_de(datos["hora"]) if estado == 200 else None
    except (SinConexion, KeyError, ValueError):
        return None
