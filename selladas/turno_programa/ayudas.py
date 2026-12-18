"""Central real (waitress, base temporal) y computadoras del programa en procesos, para las selladas del turno."""
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request

from nucleo import cifrado_enlace as cifrado

AQUI = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(AQUI, "..", ".."))
CENTRAL_REAL = os.path.join(REPO, "pruebas", "enlace", "central_real.py")
SEMILLA = 20261218
ESPERA_NODO = 120
TOPE_DE_FABRICA = 4

# Protocolo y textos del diseño verificado (DISENO-turno.md §4 y §5; textos.py sin cambio).
TUYO = "tuyo"
OCUPADO = "ocupado"
EN_TURNO = "en_turno"
TEXTO_INCIERTO = "Se perdió la conexión mientras se guardaba"


class ErrorNodo(Exception):
    def __init__(self, respuesta):
        super().__init__(respuesta.get("error"), respuesta.get("mensaje"), respuesta.get("traza"))
        self.respuesta = respuesta
        self.tipo = respuesta.get("error")
        self.mensaje = respuesta.get("mensaje") or ""


class Nodo:
    def __init__(self, carpeta, central, negocio, llave_publica, semilla=None):
        os.makedirs(carpeta, exist_ok=True)
        self.carpeta = carpeta
        self.semilla = semilla or secrets.token_bytes(32)
        entorno = dict(os.environ, NODO_CARPETA=carpeta, CENTRAL="", CENTRAL_REAL=central, LLAVE_PUBLICA=llave_publica, SEMILLA=self.semilla.hex(), ARIES_REPO=REPO, COBRO_INSTANCIA=carpeta, NEGOCIO=negocio, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        self.proceso = subprocess.Popen([sys.executable, os.path.join(AQUI, "nodo_turno.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=entorno, cwd=carpeta)
        self._candado = threading.Lock()

    def __call__(self, orden, **datos):
        with self._candado:
            self.proceso.stdin.write(json.dumps(dict(datos, orden=orden)) + "\n")
            self.proceso.stdin.flush()
            linea = self.proceso.stdout.readline()
        if not linea:
            raise RuntimeError(f"La computadora {self.carpeta} terminó sin responder a {orden}.")
        respuesta = json.loads(linea)
        if not respuesta["ok"]:
            raise ErrorNodo(respuesta)
        return respuesta["valor"]

    def cerrar(self):
        try:
            self.proceso.stdin.close()
            self.proceso.wait(timeout=30)
        except Exception:
            self.proceso.kill()


class Red:
    def __init__(self, carpeta, computadoras):
        self.carpeta = carpeta
        central = carpeta / "central"
        os.makedirs(central)
        self.base_central = str(central / "central.sqlite3")
        entorno = dict(os.environ, ARIES_REPO=REPO, CENTRAL_CARPETA=str(central), COMPUTADORAS=str(min(computadoras, TOPE_DE_FABRICA)), CODIGOS=str(computadoras), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", DJANGO_SETTINGS_MODULE="pruebas.enlace.ajustes_central", PYTHONPATH=REPO)
        self.central = subprocess.Popen([sys.executable, CENTRAL_REAL], stdout=subprocess.PIPE, text=True, env=entorno)
        datos = json.loads(self.central.stdout.readline())
        self.negocio, self.llave_publica, self.codigos = datos["negocio"], datos["llave_publica"], list(datos["codigos"])
        self.direccion = f"127.0.0.1:{datos['puerto']}"
        self.nodos = {}
        self.entorno = entorno
        if computadoras > TOPE_DE_FABRICA:
            self._subir_tope(computadoras, datos["nombre"])

    def _subir_tope(self, computadoras, nombre):
        """El dueño sube el ajuste `equipos_maximo` de Central y el tope del negocio, antes de activar ninguna computadora."""
        with sqlite3.connect(self.base_central, timeout=30) as base:
            base.execute("INSERT INTO emision_ajuste (clave, valor) VALUES ('equipos_maximo', ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (computadoras,))
        hecho = subprocess.run([sys.executable, os.path.join(REPO, "central", "manage.py"), "manage", nombre, "--equipos", str(computadoras)], capture_output=True, text=True, env=self.entorno, cwd=os.path.join(REPO, "central"), timeout=120)
        assert hecho.returncode == 0, hecho.stderr[-800:]

    def nodo(self, nombre, semilla=None, carpeta=None):
        nodo = Nodo(str(carpeta or self.carpeta / nombre), self.direccion, self.negocio, self.llave_publica, semilla)
        self.nodos[nombre] = nodo
        return nodo

    def encender(self, nombre):
        nodo = self.nodo(nombre)
        assert nodo("activar", codigo=self.codigos.pop(0)) == "activada"
        nodo("iniciar")
        return nodo

    def enlazar(self, nombre, aprobador="a"):
        nuevo = self.nodo(nombre)
        assert nuevo("activar", codigo=self.codigos.pop(0)) == "activada"
        codigo = self.nodos[aprobador]("nuevo_codigo")
        nuevo("pedir_union", codigo=codigo, nombre=f"Caja {nombre}")
        self.nodos[aprobador]("aprobar")
        nuevo("completar_union")
        return nuevo

    def gemela(self, nombre, de):
        """Segundo proceso de la MISMA computadora (como la ventana y el trabajador): misma carpeta, misma base, misma instalación."""
        original = self.nodos[de]
        return self.nodo(nombre, semilla=original.semilla, carpeta=original.carpeta)

    def alcanzar(self, *nombres):
        for nombre in nombres or list(self.nodos):
            self.nodos[nombre]("alcanzar")

    def iguales(self, *nombres):
        volcados = [self.nodos[n]("volcado")["filas"] for n in nombres]
        for nombre, otro in zip(nombres[1:], volcados[1:], strict=True):
            assert set(otro) == set(volcados[0]), nombre
            for tabla, filas in volcados[0].items():
                assert otro[tabla] == filas, (nombre, tabla)
        return volcados[0]

    def cadena(self):
        """Bitácora de Central: una sola cadena 1..N sin huecos ni dos entradas sobre la misma base."""
        with sqlite3.connect(f"file:{self.base_central}?mode=ro", uri=True) as base:
            filas = base.execute("SELECT seq, contenido FROM replica_entrada ORDER BY seq").fetchall()
        previo = cifrado.PREVIO_INICIAL
        for esperado, (seq, entrada) in enumerate(filas, start=1):
            entrada = bytes(entrada)
            enc = cifrado.leer_encabezado(entrada)
            assert seq == esperado == enc.seq and enc.previo == previo, f"cadena rota en {seq}"
            previo = cifrado.huella(entrada)
        return [bytes(e) for _, e in filas]

    def entregar(self, demorada):
        """Entrega a Central, tal cual, una petición que se quedó en el camino."""
        peticion = urllib.request.Request(f"http://{self.direccion}{demorada['ruta']}", data=json.dumps(demorada["cuerpo"]).encode(), headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(peticion, timeout=30) as respuesta:
                return respuesta.status, json.loads(respuesta.read())
        except urllib.error.HTTPError as error:
            return error.code, {}

    def cerrar(self):
        for nodo in self.nodos.values():
            nodo.cerrar()
        self.central.terminate()
        self.central.wait(timeout=30)


def ficha(azar):
    return azar.randbytes(16).hex()


def pagos(volcado):
    return volcado["cobros_pago"]


def en_hilo(funcion, *argumentos, **nombrados):
    """Corre una orden en un hilo y guarda su resultado o su error."""
    caja = {}

    def correr():
        try:
            caja["valor"] = funcion(*argumentos, **nombrados)
        except Exception as error:
            caja["error"] = error

    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    caja["hilo"] = hilo
    return caja


def esperar(caja, segundos=ESPERA_NODO):
    caja["hilo"].join(segundos)
    assert not caja["hilo"].is_alive(), "la orden no terminó"
    if "error" in caja:
        raise caja["error"]
    return caja["valor"]


def exigir_turno(respuesta, quien):
    assert respuesta["http"] == 200, f"Central no da turno a {quien}: POST /v1/enlace/turno respondió {respuesta['http']}"
    assert respuesta["respuesta"].get("estado") == TUYO, f"{quien} no recibió el turno: {respuesta['respuesta']}"
    return respuesta["respuesta"]
