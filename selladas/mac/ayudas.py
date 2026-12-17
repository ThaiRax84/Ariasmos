"""Ayudas de las selladas del lanzador de Mac (contrato 1.2.0 Mac, secciones 5.3, 7.3 y 10).

Corren en Linux sin macOS: arman en una carpeta temporal la misma forma que `Contents/Resources`
(`lanzador/lanzador_mac.py` y `app/{sistema,nucleo,datos,plantillas,VERSION,LICENSE}`) y llaman al
lanzador como lo hace la app: `python3 -E -s -B -X utf8 lanzador_mac.py <orden>`, con el entorno
del hijo de la sección 5.3 y el secreto solo por la entrada estándar. El padre corre con umask 022
(ver `conftest.py`): los permisos 0700/0600 los tiene que poner el lanzador.
"""
import http.client
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
LANZADOR = RAIZ / "mac" / "Recursos" / "lanzador_mac.py"
DEPENDENCIAS = RAIZ / "mac" / "dependencias.json"
REQUISITOS_MAC = RAIZ / "mac" / "requisitos-mac.txt"
REQUISITOS = RAIZ / "requirements.txt"
REQUISITOS_WINDOWS = RAIZ / "instalacion" / "requisitos-windows.txt"

# Textos y nombres exactos del contrato (5.3).
PROHIBIDO = "Acceso no permitido."
COOKIE = "aries_arranque"
LISTO = re.compile(r"^LISTO ([1-9][0-9]{0,4})$")
CODIGO_SECRETO_INVALIDO = 2
PIEZAS_APP = ("sistema", "nucleo", "datos", "plantillas", "VERSION", "LICENSE")
BANDERAS = ("-E", "-s", "-B", "-X", "utf8")

ESPERA_LISTO = 90
ESPERA_FIN = 5


def exigir_lanzador():
    assert LANZADOR.is_file(), "Falta mac/Recursos/lanzador_mac.py (contrato 1.2.0 Mac, sección 5.3)"


def armar_recursos(destino):
    """Copia el lanzador como en Contents/Resources/lanzador/ y enlaza el código en Contents/Resources/app/."""
    recursos = Path(destino) / "Resources"
    (recursos / "lanzador").mkdir(parents=True)
    shutil.copy2(LANZADOR, recursos / "lanzador" / "lanzador_mac.py")
    (recursos / "app").mkdir()
    for pieza in PIEZAS_APP:
        if (RAIZ / pieza).exists():
            (recursos / "app" / pieza).symlink_to(RAIZ / pieza)
    return recursos


def entorno(hogar, instancia):
    """El entorno del hijo, exacto (5.3): solo HOME, PATH, LANG y COBRO_INSTANCIA."""
    return {"HOME": str(hogar), "PATH": "/usr/bin:/bin", "LANG": "es_MX.UTF-8", "COBRO_INSTANCIA": str(instancia)}


def orden(recursos, *argumentos):
    return [sys.executable, *BANDERAS, str(Path(recursos) / "lanzador" / "lanzador_mac.py"), *argumentos]


def manage(recursos, env, *argumentos, limite=600):
    resultado = subprocess.run(
        orden(recursos, "manage", *argumentos),
        env=env,
        cwd=env["HOME"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=limite,
        check=False,
    )
    assert resultado.returncode == 0, f"manage {' '.join(argumentos)} salió con {resultado.returncode}:\n{resultado.stdout[-2000:]}\n{resultado.stderr[-2000:]}"
    return resultado


class Hijo:
    """Un hijo del lanzador con la entrada por tubo y su salida guardada a archivo (como servidor.log)."""

    def __init__(self, recursos, env, orden_hijo, registro, entrada=None):
        self.registro = Path(registro)
        self.renglones = queue.Queue()
        self.salida = []
        self.proceso = subprocess.Popen(
            orden(recursos, orden_hijo),
            env=env,
            cwd=env["HOME"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            )
        threading.Thread(target=self._leer, daemon=True).start()
        if entrada is not None:
            self.proceso.stdin.write(entrada.encode("utf-8"))
            self.proceso.stdin.flush()

    def _leer(self):
        with self.registro.open("ab") as archivo:
            for crudo in iter(self.proceso.stdout.readline, b""):
                archivo.write(crudo)
                archivo.flush()
                texto = crudo.decode("utf-8", "replace").rstrip("\r\n")
                self.salida.append(texto)
                self.renglones.put(texto)
        self.renglones.put(None)

    def texto(self):
        return "\n".join(self.salida[-40:])

    def esperar_listo(self):
        limite = time.monotonic() + ESPERA_LISTO
        while time.monotonic() < limite:
            try:
                renglon = self.renglones.get(timeout=max(0.1, limite - time.monotonic()))
            except queue.Empty:
                break
            if renglon is None:
                break
            encontrado = LISTO.match(renglon)
            if encontrado:
                puerto = int(encontrado.group(1))
                assert 1024 <= puerto <= 65535, renglon
                return puerto
        raise AssertionError(f"El servidor no imprimió «LISTO <puerto>» (código {self.proceso.poll()}):\n{self.texto()}")

    def cerrar_entrada(self):
        try:
            self.proceso.stdin.close()
        except OSError:
            pass

    def termina_en(self, segundos=ESPERA_FIN):
        try:
            return self.proceso.wait(timeout=segundos)
        except subprocess.TimeoutExpired:
            return None

    def matar(self):
        if self.proceso.poll() is None:
            self.proceso.kill()
            self.proceso.wait(timeout=10)


def pedir(puerto, ruta="/", host=None, cookie=None, cabeceras=None, metodo="GET", cuerpo=None):
    """Petición cruda a 127.0.0.1:<puerto> con el Host que se quiera (sin que http.client lo ponga)."""
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=30)
    try:
        conexion.putrequest(metodo, ruta, skip_host=True, skip_accept_encoding=True)
        if host is not False:
            conexion.putheader("Host", host if host is not None else f"127.0.0.1:{puerto}")
        if cookie is not None:
            conexion.putheader("Cookie", cookie)
        for nombre, valor in (cabeceras or {}).items():
            conexion.putheader(nombre, valor)
        datos = (cuerpo or "").encode("utf-8")
        if metodo == "POST":
            conexion.putheader("Content-Type", "application/x-www-form-urlencoded")
            conexion.putheader("Content-Length", str(len(datos)))
        conexion.endheaders(datos if metodo == "POST" else None)
        respuesta = conexion.getresponse()
        return respuesta.status, {k.lower(): v for k, v in respuesta.getheaders()}, respuesta.read()
    finally:
        conexion.close()


def es_prohibido(respuesta):
    estado, cabeceras, cuerpo = respuesta
    return (
        estado == 403
        and cabeceras.get("content-type", "").startswith("text/plain")
        and "no-store" in cabeceras.get("cache-control", "")
        and cuerpo.decode("utf-8", "replace").strip() == PROHIBIDO
    )


def acepta_conexiones(puerto):
    try:
        pedir(puerto)
    except OSError:
        return False
    return True


def ips_de_dispositivos(instancia):
    base = Path(instancia) / "cobro.sqlite3"
    with sqlite3.connect(f"file:{base}?mode=ro", uri=True) as conexion:
        return [fila[0] for fila in conexion.execute("SELECT ip FROM cuentas_dispositivo")]


def procesos_de(pid):
    """El proceso y todos sus descendientes vivos (por /proc)."""
    hijos = {}
    for entrada in Path("/proc").iterdir():
        if entrada.name.isdigit():
            try:
                campos = (entrada / "stat").read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            hijos.setdefault(int(campos[1]), []).append(int(entrada.name))
    encontrados, pendientes = [], [pid]
    while pendientes:
        actual = pendientes.pop()
        encontrados.append(actual)
        pendientes.extend(hijos.get(actual, []))
    return encontrados


def vivo(pid):
    try:
        estado = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return False
    return "\nState:\tZ" not in estado and "\nState:\tX" not in estado


def archivos_que_contienen(raiz, texto):
    buscado = texto.encode("utf-8")
    hallados = []
    for carpeta, _, archivos in os.walk(raiz):
        for nombre in archivos:
            ruta = Path(carpeta) / nombre
            if ruta.is_symlink() or not ruta.is_file():
                continue
            if buscado in ruta.read_bytes():
                hallados.append(str(ruta))
    return hallados


def copiar_instancia(plantilla, destino):
    """Copia la instancia ya migrada conservando permisos y apunta su base a la copia."""
    shutil.copytree(plantilla, destino, symlinks=True)
    archivo = Path(destino) / "configuracion.json"
    texto = archivo.read_text(encoding="utf-8").replace(str(plantilla), str(destino))
    with archivo.open("r+", encoding="utf-8") as escritura:
        escritura.seek(0)
        escritura.write(texto)
        escritura.truncate()
    return Path(destino)
