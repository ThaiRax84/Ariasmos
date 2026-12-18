"""Central de verdad (waitress, base temporal) y tres computadoras del programa en procesos separados, con el cliente real por HTTP."""
import json
import os
import subprocess
import sys
import threading
from collections import Counter

import pytest

from pruebas.enlace.procesos import REPO, Computadora, ErrorNodo

AQUI = os.path.dirname(os.path.abspath(__file__))
COMPUTADORAS = 3
TIEMPO = 30
COBROS_POR_EQUIPO = 6
PNG = bytes.fromhex("89504e470d0a1a0a") + os.urandom(64)


class CentralReal:
    def __init__(self, carpeta, computadoras):
        os.makedirs(carpeta)
        self.entorno = dict(os.environ, ARIES_REPO=REPO, CENTRAL_CARPETA=str(carpeta), COMPUTADORAS=str(computadoras), CODIGOS=str(computadoras + 1), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", DJANGO_SETTINGS_MODULE="pruebas.enlace.ajustes_central", PYTHONPATH=REPO)
        self.proceso = subprocess.Popen([sys.executable, os.path.join(AQUI, "central_real.py")], stdout=subprocess.PIPE, text=True, env=self.entorno)
        datos = json.loads(self.proceso.stdout.readline())
        self.negocio, self.nombre, self.llave_publica, self.codigos = datos["negocio"], datos["nombre"], datos["llave_publica"], datos["codigos"]
        self.direccion = f"127.0.0.1:{datos['puerto']}"

    def comando(self, *argumentos, esperado=0):
        hecho = subprocess.run([sys.executable, os.path.join(REPO, "central", "manage.py"), *argumentos], capture_output=True, text=True, env=self.entorno, cwd=os.path.join(REPO, "central"), timeout=60)
        assert hecho.returncode == esperado, hecho.stderr[-800:]
        return hecho.stdout + hecho.stderr

    def peek_enlace(self):
        return self.comando("peek", self.nombre, "enlace")

    def cerrar(self):
        self.proceso.terminate()
        self.proceso.wait(timeout=30)


class Red:
    def __init__(self, carpeta, computadoras=COMPUTADORAS):
        self.carpeta = carpeta
        self.central = CentralReal(carpeta / "central", computadoras)
        self.equipos = {}

    def computadora(self, nombre, **extra):
        entorno = {"CENTRAL_REAL": self.central.direccion, "LLAVE_PUBLICA": self.central.llave_publica, **extra}
        self.equipos[nombre] = Computadora(str(self.carpeta / nombre), "", negocio=self.central.negocio, **entorno)
        return self.equipos[nombre]

    def alcanzados(self, *nombres, seq=None):
        seq = seq or max(self.equipos[n]("estado")["seq"] for n in nombres)
        return [self.equipos[n]("esperar_seq", seq=seq, segundos=TIEMPO) for n in nombres]

    def volcados_iguales(self, *nombres):
        volcados = [self.equipos[n]("volcado")["filas"] for n in nombres]
        for otro in volcados[1:]:
            assert set(otro) == set(volcados[0])
            for tabla, filas in volcados[0].items():
                assert otro[tabla] == filas, tabla
        return volcados[0]

    def cerrar(self):
        for equipo in self.equipos.values():
            try:
                equipo.cerrar()
            except Exception:
                equipo.proceso.kill()
        self.central.cerrar()


@pytest.fixture(scope="module")
def red(tmp_path_factory):
    red = Red(tmp_path_factory.mktemp("punta_a_punta"))
    try:
        yield red
    finally:
        red.cerrar()


def con_guiones(codigo):
    return "-".join(codigo[i : i + 4] for i in range(0, len(codigo), 4)).lower()


def enlazar(red, aprobador, nuevo):
    codigo = red.equipos[aprobador]("nuevo_codigo")
    red.equipos[nuevo]("pedir_union", codigo=con_guiones(codigo), nombre=f"Caja {nuevo}")
    red.equipos[aprobador]("aprobar")
    red.equipos[nuevo]("completar_union")
    red.equipos[nuevo]("avisos")


def cobrar_a_la_vez(red, nombres):
    errores = []

    def cobrar(nombre):
        try:
            for i in range(COBROS_POR_EQUIPO):
                red.equipos[nombre]("cobro", nombre="Ana", importe=1000 + 100 * i)
        except Exception as error:
            errores.append(error)

    hilos = [threading.Thread(target=cobrar, args=(n,)) for n in nombres]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores, errores


def test_tres_computadoras_con_central_de_verdad(red):
    central = red.central
    for nombre in "abc":
        red.computadora(nombre)
    a, b, c = red.equipos["a"], red.equipos["b"], red.equipos["c"]
    for nombre, codigo in zip("abc", central.codigos[:COMPUTADORAS], strict=True):
        assert red.equipos[nombre]("activar", codigo=codigo) == "activada", nombre

    assert "sin enlace" in central.peek_enlace()

    # 1. Encender en A
    assert a("iniciar")["estado"]["seq"] == 2
    assert "cabeza 2 " in central.peek_enlace() and "computadoras admitidas 1 de 3" in central.peek_enlace()
    assert a("avisos") is True

    # 2. Unir B con el código tecleado en minúsculas y con guiones; conserva su licencia y la vuelve a cifrar con la clave del negocio
    propia = b("identidad")
    enlazar(red, "a", "b")
    unida = b("identidad")
    assert unida["huella"] == propia["huella"] and unida["clave"] == a("identidad")["clave"] != propia["clave"]
    assert b("renovar") == "renovada"
    assert "computadoras admitidas 2 de 3" in central.peek_enlace()
    estados = red.alcanzados("a", "b")
    assert estados[0]["corta"] == estados[1]["corta"] and estados[0]["seq"] == estados[1]["seq"]
    assert [e["nombre"] for e in a("resumen")["equipos"]] == ["Computadora A", "Caja b"]
    assert b("resumen")["activo"]

    # 3. Altas y cobros en los dos sentidos; B se entera por el aviso, sin que nadie le pregunte
    a("alta", nombre="Ana")
    seq = a("estado")["seq"]
    assert b("esperar_seq", seq=seq, segundos=TIEMPO)["seq"] == seq
    b("alta", nombre="Beto")
    a("cobro", nombre="Ana", importe=5000)
    b("cobro", nombre="Beto", importe=7000)
    b("cobro", nombre="Ana", importe=1500)
    red.alcanzados("a", "b")
    red.volcados_iguales("a", "b")
    assert a("estado")["corta"] == b("estado")["corta"]

    # 4. Los dos cobran al mismo tiempo: ningún cobro repetido ni perdido
    antes = len(red.volcados_iguales("a", "b")["cobros_pago"])
    cobrar_a_la_vez(red, "ab")
    red.alcanzados("a", "b")
    despues = red.volcados_iguales("a", "b")
    assert len(despues["cobros_pago"]) == antes + 2 * COBROS_POR_EQUIPO
    assert max(Counter(despues["cobros_pago"]).values()) == 1
    assert a("estado")["corta"] == b("estado")["corta"]

    # 5. Archivo subido en A, visible en B
    nombre = a("archivo_subir", contenido=PNG.hex())
    red.alcanzados("a", "b")
    assert b("archivo_leer", nombre=nombre) == PNG.hex()

    # 6. Tope: Central reduce a 2 computadoras; C ya no cabe aunque la licencia de A aún diga 3
    central.comando("manage", central.nombre, "--equipos", "2")
    codigo = a("nuevo_codigo")
    with pytest.raises(ErrorNodo) as sin_lugar:
        c("pedir_union", codigo=codigo, nombre="Caja c")
    assert "todas las computadoras que permite su licencia" in sin_lugar.value.respuesta["mensaje"]
    assert a("renovar") == "renovada"
    with pytest.raises(ErrorNodo) as tope:
        a("nuevo_codigo")
    assert "Ya están enlazadas todas las computadoras" in tope.value.respuesta["mensaje"]

    # 7. Baja de B: Central deja de admitirla y ella lo dice
    a("baja", equipo=b("id"))
    assert "computadoras admitidas 1 de 2" in central.peek_enlace()
    assert b("central", desde=1) == {"rechazo": 403}
    fuera = b("esperar_seq", seq=a("estado")["seq"], segundos=TIEMPO)
    assert fuera["detenido"] == "fuera"
    with pytest.raises(ErrorNodo) as guardar:
        b("cobro", nombre="Ana", importe=100)
    assert "ya no comparte datos" in guardar.value.respuesta["mensaje"]

    # 8. Con el lugar libre, C se une y llega igual que A, aun con la llave de la época nueva
    enlazar(red, "a", "c")
    red.alcanzados("a", "c")
    red.volcados_iguales("a", "c")
    assert c("archivo_leer", nombre=nombre) == PNG.hex()
    c("cobro", nombre="Ana", importe=900)
    red.alcanzados("a", "c")
    red.volcados_iguales("a", "c")

    # 9. Borrar el enlace deja el negocio listo para repetir
    central.comando("enlace_borrar", central.nombre, esperado=1)
    assert "Listo" in central.comando("enlace_borrar", central.nombre, "--confirmar")
    assert "sin enlace" in central.peek_enlace()
