import hmac
import os
import re
import sys
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "app"
LOCAL = "127.0.0.1"
COOKIE = "aries_arranque"
SECRETO = re.compile(rb"[0-9a-f]{64}")
USO = 64


def preparar():
    os.umask(0o077)
    for ruta in (RAIZ / "sistema", RAIZ):
        sys.path.insert(0, str(ruta))
    os.environ["DJANGO_SETTINGS_MODULE"] = "proyecto.ajustes"
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)


def morir_al_cerrarse_la_entrada():
    # Se lee el descriptor 0 sin pasar por sys.stdin: un hilo bloqueado en su búfer aborta el intérprete al salir.
    def vigilar():
        try:
            while os.read(0, 4096):
                pass
        finally:
            os._exit(0)

    threading.Thread(target=vigilar, daemon=True).start()


def leer_renglon_de_entrada(maximo):
    renglon = b""
    while len(renglon) < maximo and not renglon.endswith(b"\n"):
        byte = os.read(0, 1)
        if not byte:
            break
        renglon += byte
    return renglon.rstrip(b"\n")


def leer_secreto():
    renglon = leer_renglon_de_entrada(130)
    if not SECRETO.fullmatch(renglon):
        print("El secreto de arranque no es válido.", file=sys.stderr)
        sys.exit(2)
    return renglon.decode("ascii")


def cookies(cabecera):
    pares = [parte.partition("=") for parte in cabecera.split(";")]
    return [(nombre.strip(), valor.strip()) for nombre, _, valor in pares]


class Guardia:
    def __init__(self, aplicacion, secreto):
        self._aplicacion = aplicacion
        self._secreto = secreto.encode("ascii")

    def __call__(self, entorno, responder):
        galletas = cookies(entorno.get("HTTP_COOKIE", ""))
        if not self._permitido(entorno, galletas):
            return self._negar(responder)
        self._limpiar(entorno, galletas)
        return self._aplicacion(entorno, responder)

    def _permitido(self, entorno, galletas):
        if entorno.get("REMOTE_ADDR") != LOCAL:
            return False
        if entorno.get("HTTP_HOST") != f"{LOCAL}:{entorno.get('SERVER_PORT')}":
            return False
        valores = [valor for nombre, valor in galletas if nombre == COOKIE]
        return len(valores) == 1 and hmac.compare_digest(valores[0].encode("latin-1"), self._secreto)

    @staticmethod
    def _negar(responder):
        cuerpo = b"Acceso no permitido."
        responder("403 Forbidden", [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(cuerpo))),
            ("Cache-Control", "no-store"),
        ])
        return [cuerpo]

    @staticmethod
    def _limpiar(entorno, galletas):
        resto = [f"{nombre}={valor}" for nombre, valor in galletas if nombre != COOKIE]
        if resto:
            entorno["HTTP_COOKIE"] = "; ".join(resto)
        else:
            entorno.pop("HTTP_COOKIE", None)
        for clave in [k for k in entorno if k.startswith("HTTP_X_FORWARDED_") or k == "HTTP_FORWARDED"]:
            del entorno[clave]


def manage(argumentos):
    if argumentos[:1] == ["version"]:
        argumentos = ["ariasmos_version", *argumentos[1:]]
    sys.argv = ["manage.py", *argumentos]
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


def servidor():
    secreto = leer_secreto()
    morir_al_cerrarse_la_entrada()
    import django

    django.setup()
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application
    from transferencias import agenda
    from waitress import create_server

    agenda.programar_pendientes()
    aplicacion = Guardia(StaticFilesHandler(get_wsgi_application()), secreto)
    escucha = create_server(aplicacion, host=LOCAL, port=0, threads=8, ident="servidor", clear_untrusted_proxy_headers=True)
    print(f"LISTO {escucha.effective_port}", flush=True)
    escucha.run()


def trabajador():
    morir_al_cerrarse_la_entrada()
    import django

    django.setup()
    from django.core.management import CommandError, call_command

    try:
        call_command("trabajador")
    except CommandError as error:
        print(error, file=sys.stderr)
        sys.exit(1)


def main(argumentos):
    preparar()
    if argumentos[:1] == ["manage"]:
        manage(argumentos[1:])
    elif argumentos == ["servidor"]:
        servidor()
    elif argumentos == ["trabajador"]:
        trabajador()
    else:
        print("Uso: lanzador_mac.py manage <argumentos…> | servidor | trabajador", file=sys.stderr)
        sys.exit(USO)


if __name__ == "__main__":
    main(sys.argv[1:])
