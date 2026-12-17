import json
import os
import secrets
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("ARIES_REPO", os.path.abspath(os.path.join(AQUI, "..", "..")))


class ErrorNodo(Exception):
    def __init__(self, respuesta):
        super().__init__(respuesta.get("error"), respuesta.get("mensaje"), respuesta.get("traza"))
        self.respuesta = respuesta
        self.tipo = respuesta.get("error")


class Computadora:
    def __init__(self, carpeta, central, semilla=None, negocio="", **entorno_extra):
        os.makedirs(carpeta, exist_ok=True)
        self.semilla = semilla or secrets.token_bytes(32)
        entorno = dict(os.environ, NODO_CARPETA=carpeta, CENTRAL=central, SEMILLA=self.semilla.hex(), ARIES_REPO=REPO, COBRO_INSTANCIA=carpeta, NEGOCIO=negocio, PYTHONDONTWRITEBYTECODE="1", **entorno_extra)
        self.proceso = subprocess.Popen([sys.executable, os.path.join(AQUI, "nodo.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=entorno, cwd=carpeta)

    def __call__(self, orden, **datos):
        self.proceso.stdin.write(json.dumps(dict(datos, orden=orden)) + "\n")
        self.proceso.stdin.flush()
        respuesta = json.loads(self.proceso.stdout.readline())
        if not respuesta["ok"]:
            raise ErrorNodo(respuesta)
        return respuesta["valor"]

    def cerrar(self):
        self.proceso.stdin.close()
        self.proceso.wait(timeout=30)
