import os
import random
import shutil
import sqlite3
import threading

import pytest
from enlace import motor

from nucleo import cifrado_enlace as cripto
from pruebas.enlace.central_simulada import CentralSimulada
from pruebas.enlace.procesos import Computadora, ErrorNodo

SEMILLA = 20261217


@pytest.fixture(scope="session")
def plantilla(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("plantilla")
    azar = random.Random(SEMILLA)
    datos = {"negocio": azar.randbytes(16), "semilla_a": azar.randbytes(32), "carpeta": carpeta}
    CentralSimulada(str(carpeta / "central.sqlite3"))
    a = Computadora(str(carpeta / "a"), str(carpeta / "central.sqlite3"), datos["semilla_a"], datos["negocio"].hex())
    datos["hoja"] = bytes.fromhex(a("iniciar")["recuperacion"])
    a.cerrar()
    return datos


class Negocio:
    def __init__(self, plantilla, destino, **entorno):
        shutil.copytree(plantilla["carpeta"], destino)
        self.carpeta = destino
        self.central = str(destino / "central.sqlite3")
        self.plantilla = plantilla
        self.entorno = entorno
        self.equipos = {"a": Computadora(str(destino / "a"), self.central, plantilla["semilla_a"], plantilla["negocio"].hex(), **entorno)}

    def enlazar(self, nombre, aprobador="a", **entorno):
        nuevo = Computadora(str(self.carpeta / nombre), self.central, negocio=self.plantilla["negocio"].hex(), **{**self.entorno, **entorno})
        codigo = self.equipos[aprobador]("nuevo_codigo")
        nuevo("pedir_union", codigo=codigo, nombre=nombre)
        self.equipos[aprobador]("aprobar")
        nuevo("completar_union")
        self.equipos[nombre] = nuevo
        return nuevo

    def alcanzar_todos(self):
        for equipo in self.equipos.values():
            equipo("alcanzar")

    def iguales(self, nombres=None):
        volcados = [self.equipos[n]("volcado") for n in (nombres or self.equipos)]
        for otro in volcados[1:]:
            assert set(otro["filas"]) == set(volcados[0]["filas"])
            for tabla, filas in volcados[0]["filas"].items():
                assert otro["filas"][tabla] == filas, tabla
        return volcados[0]

    def cerrar(self):
        for equipo in self.equipos.values():
            equipo.cerrar()


@pytest.fixture
def negocio(plantilla, tmp_path):
    n = Negocio(plantilla, tmp_path / "negocio")
    yield n
    n.cerrar()


def _pagos(volcado):
    return len(volcado["filas"]["cobros_pago"])


def test_dos_computadoras_quedan_iguales_fila_por_fila(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alta", nombre="Beto")
    a("alcanzar")
    a("cobro", nombre="Beto", importe=100000)
    b("alcanzar")
    b("cobro", nombre="Ana", importe=50000)
    negocio.alcanzar_todos()
    volcado = negocio.iguales()
    assert _pagos(volcado) == 2
    assert a("estado")["corta"] == b("estado")["corta"]


@pytest.mark.parametrize("semilla", [SEMILLA, 1, 2])
def test_intercalados_adversos_con_semilla(negocio, semilla):
    azar = random.Random(semilla)
    negocio.enlazar("b")
    negocio.enlazar("c", aprobador="b")
    nombres = list(negocio.equipos)
    altas, cobros = [], 0
    for paso in range(45):
        equipo = negocio.equipos[azar.choice(nombres)]
        if azar.random() < 0.3:
            equipo("alcanzar")
        if not altas or azar.random() < 0.35:
            altas.append((f"T{paso}", equipo("alta", nombre=f"T{paso}")))
            continue
        equipo("alcanzar")
        equipo("cobro", nombre=azar.choice(altas)[0], importe=azar.choice([5000, 10000, 25000]))
        cobros += 1
    negocio.alcanzar_todos()
    volcado = negocio.iguales()
    assert len({m for _, m in altas}) == len(altas)
    assert _pagos(volcado) == cobros
    _cadena_lineal(negocio)
    assert sum(e("estado")["conflictos"] for e in negocio.equipos.values()) > 0


def _cadena_lineal(negocio):
    with sqlite3.connect(negocio.central) as base:
        filas = base.execute("SELECT seq, entrada FROM entradas ORDER BY seq").fetchall()
    previo = cripto.PREVIO_INICIAL
    for esperado, (seq, entrada) in enumerate(filas, start=1):
        enc = cripto.leer_encabezado(entrada)
        assert seq == esperado == enc.seq and enc.previo == previo
        previo = cripto.huella(entrada)
    for equipo in negocio.equipos.values():
        assert equipo("estado")["cabeza"] == previo.hex()


def test_escritores_simultaneos_no_duplican_cobros(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alcanzar")
    errores, hechos = [], []

    def cobrar(equipo, veces):
        for _ in range(veces):
            try:
                hechos.append(equipo("cobro", nombre="Ana", importe=5000))
            except ErrorNodo as error:
                errores.append(error.respuesta)

    hilos = [threading.Thread(target=cobrar, args=(e, 15)) for e in (a, b)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores
    negocio.alcanzar_todos()
    volcado = negocio.iguales()
    assert _pagos(volcado) == 30 and len(set(hechos)) == 30
    _cadena_lineal(negocio)
    print("conflictos resueltos:", a("estado")["conflictos"] + b("estado")["conflictos"])


def test_corte_despues_de_aceptar_no_duplica(negocio):
    a = negocio.equipos["a"]
    negocio.enlazar("b")
    a("alta", nombre="Ana")
    a("cortar", despues=True)
    with pytest.raises(ErrorNodo) as error:
        a("cobro", nombre="Ana", importe=5000)
    assert error.value.tipo == "SinCentral" and a("estado")["pendiente"]
    # El motor resuelve la entrada pendiente por sí mismo antes de la siguiente escritura: reenvía los mismos bytes.
    a("cobro", nombre="Ana", importe=7000)
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 2


def test_corte_antes_de_llegar_y_otro_toma_el_turno(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alcanzar")
    a("cortar", despues=False)
    with pytest.raises(ErrorNodo):
        a("cobro", nombre="Ana", importe=5000)
    b("cobro", nombre="Ana", importe=9000)
    assert a("resolver") == "descartada"
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 1


def _alterar_central(negocio, sql, *params):
    with sqlite3.connect(negocio.central) as base:
        base.execute(sql, params)


def test_central_altera_un_bit(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    with sqlite3.connect(negocio.central) as base:
        seq, entrada = base.execute("SELECT seq, entrada FROM entradas ORDER BY seq DESC LIMIT 1").fetchone()
        alterada = bytearray(entrada)
        alterada[len(alterada) // 2] ^= 1
        base.execute("UPDATE entradas SET entrada = ? WHERE seq = ?", (bytes(alterada), seq))
    with pytest.raises(ErrorNodo) as error:
        b("alcanzar")
    assert error.value.tipo == "ErrorEntrada"


def test_central_retrocede_y_bifurca(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    _alterar_central(negocio, "DELETE FROM entradas WHERE seq = (SELECT max(seq) FROM entradas)")
    b("alta", nombre="Beto")
    with pytest.raises(ErrorNodo) as error:
        a("alcanzar")
    assert error.value.tipo == "CentralMintio"
    with pytest.raises(ErrorNodo) as escritura:
        a("cobro", nombre="Ana", importe=5000)
    assert escritura.value.tipo in ("CentralMintio",)
    assert a("estado")["corta"] != b("estado")["corta"]


def test_baja_con_rotacion_de_llave(negocio):
    a, b, c = negocio.equipos["a"], negocio.enlazar("b"), negocio.enlazar("c")
    negocio.alcanzar_todos()
    c_id = c("id")
    a("baja", equipo=c_id)
    with sqlite3.connect(negocio.central) as base:
        assert base.execute("SELECT instalacion FROM quitadas").fetchall() == [(c_id * 2,)]
    a("alta", nombre="Ana")
    b("alcanzar")
    assert b("estado")["epoca"] == 2
    with pytest.raises(ErrorNodo) as error:
        c("alcanzar")
    assert error.value.tipo == "ErrorEntrada" and "epoca_desconocida" in error.value.respuesta["mensaje"]
    with sqlite3.connect(negocio.central) as base:
        ultima = base.execute("SELECT seq, entrada FROM entradas ORDER BY seq DESC LIMIT 1").fetchone()
    with sqlite3.connect(os.path.join(negocio.carpeta, "c", "cobro.sqlite3")) as base:
        epoca1 = base.execute("SELECT llave FROM _replica_llaves WHERE epoca = 1").fetchone()[0]
    falsa = cripto.sellar_entrada(cripto.DATOS, negocio.plantilla["negocio"], 1, epoca1, ultima[0] + 1, cripto.huella(ultima[1]), _equipo_de(negocio, "c"), cripto.leer_encabezado(ultima[1]).esquema, motor.empaquetar_sentencias({"s": [], "c": 0}))
    assert CentralSimulada(negocio.central).anexar(falsa)["estado"] == "aceptada"
    with pytest.raises(ErrorNodo) as rechazo:
        b("alcanzar")
    assert "equipo_no_autorizado" in rechazo.value.respuesta["mensaje"]


def _equipo_de(negocio, nombre):
    return cripto.Equipo(negocio.equipos[nombre].semilla)


def test_recuperacion_sin_ningun_equipo(negocio, tmp_path):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alcanzar")
    b("cobro", nombre="Ana", importe=5000)
    a("baja", equipo=b("id"))
    a("alta", nombre="Beto")
    a("foto")
    a("cobro", nombre="Beto", importe=10000)
    esperado = a("volcado")
    rescate = Computadora(str(tmp_path / "rescate"), negocio.central, negocio=negocio.plantilla["negocio"].hex())
    try:
        hecho = rescate("recuperar", negocio=negocio.plantilla["negocio"].hex(), recuperacion=negocio.plantilla["hoja"].hex())
        assert hecho["entradas_aplicadas"] == 1
        assert rescate("volcado")["filas"] == esperado["filas"]
        with pytest.raises(ErrorNodo):
            rescate("recuperar", negocio=negocio.plantilla["negocio"].hex(), recuperacion=os.urandom(32).hex())
    finally:
        rescate.cerrar()
