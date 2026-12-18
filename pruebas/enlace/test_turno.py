"""Turno justo: computadoras reales en procesos separados. Aquí la Central es la simulada con fila en archivo; la carga contra Central de verdad está al final."""
import os
import sqlite3
import threading
import time

import pytest

from pruebas.enlace.central_simulada import CentralSimulada
from pruebas.enlace.procesos import REPO, Computadora, ErrorNodo
from pruebas.enlace.test_punta_a_punta import Red, cobrar_a_la_vez, enlazar
from pruebas.enlace.test_replica import (  # noqa: F401
    Negocio,
    _cadena_lineal,
    _pagos,
    plantilla,
)

TURNOS_EN_CENTRAL = os.path.exists(os.path.join(REPO, "central", "replica", "turnos.py"))


@pytest.fixture
def negocio_de(plantilla, tmp_path):  # noqa: F811
    creados = []

    def crear(**entorno):
        negocio = Negocio(plantilla, tmp_path / f"negocio{len(creados)}", **entorno)
        creados.append(negocio)
        return negocio

    yield crear
    for negocio in creados:
        negocio.cerrar()


def cobrar_sin_parar(equipo, veces, errores):
    for _ in range(veces):
        try:
            equipo("cobro", nombre="Ana", importe=5000)
        except ErrorNodo as error:
            errores.append(error.tipo)


def correr_a_la_vez(*tareas):
    hilos = [threading.Thread(target=tarea) for tarea in tareas]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()


def con_turno_ajeno(negocio, plazo):
    dueno = CentralSimulada(negocio.central, "dueno-que-no-anexa", plazo=plazo)
    dueno.turno("dueno")
    return dueno


def entradas_en_central(negocio):
    with sqlite3.connect(negocio.central) as base:
        return base.execute("SELECT count(*) FROM entradas").fetchone()[0]


def filas_de_turno(negocio):
    with sqlite3.connect(negocio.central) as base:
        return base.execute("SELECT count(*) FROM fila").fetchone()[0], base.execute("SELECT count(*) FROM turno").fetchone()[0]


def esperar_fila(negocio, cuantos):
    limite = time.monotonic() + 20
    while filas_de_turno(negocio)[0] != cuantos:
        assert time.monotonic() < limite
        time.sleep(0.02)


def preparar(negocio, nombres):
    negocio.equipos["a"]("alta", nombre="Ana")
    for nombre in nombres:
        negocio.enlazar(nombre)
    negocio.alcanzar_todos()


def comprobar_carga(negocio, errores, esperados):
    assert not errores
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == esperados
    _cadena_lineal(negocio)
    ejecuciones = sum(e("estado")["ejecuciones"] for e in negocio.equipos.values())
    assert ejecuciones <= 2 * esperados, ejecuciones


@pytest.mark.parametrize("computadoras", [2, 6])
def test_carga_sostenida_nadie_queda_sin_turno_ni_repite_cobros(negocio_de, computadoras):
    negocio = negocio_de()
    preparar(negocio, "bcdef"[: computadoras - 1])
    errores = []
    correr_a_la_vez(*(lambda e=e: cobrar_sin_parar(e, 8, errores) for e in negocio.equipos.values()))
    comprobar_carga(negocio, errores, 8 * computadoras)


def test_computadora_lenta_guarda_todo_mientras_las_rapidas_no_paran(negocio_de):
    negocio = negocio_de()
    preparar(negocio, "b")
    lenta = negocio.enlazar("c", RETRASO="0.4")
    negocio.alcanzar_todos()
    errores = []
    correr_a_la_vez(lambda: cobrar_sin_parar(negocio.equipos["a"], 25, errores), lambda: cobrar_sin_parar(negocio.equipos["b"], 25, errores), lambda: cobrar_sin_parar(lenta, 5, errores))
    comprobar_carga(negocio, errores, 55)


def test_ventana_y_trabajador_de_la_misma_computadora_guardan_a_la_vez(negocio_de):
    negocio = negocio_de()
    preparar(negocio, "b")
    trabajador = Computadora(str(negocio.carpeta / "a"), negocio.central, negocio.plantilla["semilla_a"], negocio.plantilla["negocio"].hex())
    negocio.equipos["trabajador"] = trabajador
    errores = []

    def en_hilos(equipo):
        errores.extend(equipo("cobros_en_hilos", nombre="Ana", importe=5000, hilos=2, veces=4))

    correr_a_la_vez(lambda: en_hilos(negocio.equipos["a"]), lambda: en_hilos(trabajador), lambda: cobrar_sin_parar(negocio.equipos["b"], 10, errores))
    del negocio.equipos["trabajador"]
    trabajador.cerrar()
    assert not errores
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 26
    _cadena_lineal(negocio)


def test_el_dueno_del_turno_muere_y_el_siguiente_pasa_al_vencer_el_plazo(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="1.5")
    preparar(negocio, "b")
    con_turno_ajeno(negocio, 1.5)
    inicio = time.monotonic()
    negocio.equipos["b"]("cobro", nombre="Ana", importe=5000)
    assert 1.4 <= time.monotonic() - inicio < 8
    assert negocio.equipos["b"]("estado")["ejecuciones"] == 2
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 1


def test_central_se_reinicia_a_media_fila_y_la_espera_se_repite_con_la_misma_ficha(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="30")
    preparar(negocio, "b")
    dueno = con_turno_ajeno(negocio, 30)
    errores = []
    esperando = threading.Thread(target=lambda: cobrar_sin_parar(negocio.equipos["b"], 1, errores))
    esperando.start()
    esperar_fila(negocio, 1)
    dueno.reiniciar()
    esperando.join(30)
    assert not esperando.is_alive() and not errores
    assert filas_de_turno(negocio) == (0, 0)
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 1


def test_corte_despues_de_anexar_con_turno_deja_una_sola_entrada_con_los_mismos_bytes(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="3")
    preparar(negocio, "b")
    a, b = negocio.equipos["a"], negocio.equipos["b"]
    con_turno_ajeno(negocio, 3)
    antes = entradas_en_central(negocio)
    a("cortar", despues=True)
    with pytest.raises(ErrorNodo) as error:
        a("cobro", nombre="Ana", importe=5000)
    assert error.value.tipo == "SinCentral" and a("estado")["pendiente"]
    assert entradas_en_central(negocio) == antes + 1 and filas_de_turno(negocio) == (0, 0)
    inicio = time.monotonic()
    b("alcanzar")
    b("cobro", nombre="Ana", importe=7000)
    assert time.monotonic() - inicio < 3, "la entrada ya entró y soltó el turno: b no espera ningún plazo"
    assert a("resolver") == "entro"
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 2 and entradas_en_central(negocio) == antes + 2


def test_pendiente_que_nunca_llego_bajo_turno_ajeno_pide_turno_y_recibe_veredicto_definitivo(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="1")
    preparar(negocio, "b")
    a = negocio.equipos["a"]
    a("cortar", despues=False)
    with pytest.raises(ErrorNodo):
        a("cobro", nombre="Ana", importe=5000)
    con_turno_ajeno(negocio, 1)
    assert a("resolver") == "entro"
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 1


def test_entrada_ya_guardada_durante_turno_ajeno_dice_ya_estaba_y_no_se_pide_turno(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="30")
    preparar(negocio, "b")
    a = negocio.equipos["a"]
    a("cortar", despues=True)
    with pytest.raises(ErrorNodo):
        a("cobro", nombre="Ana", importe=5000)
    con_turno_ajeno(negocio, 30)
    assert a("resolver") == "entro"
    assert filas_de_turno(negocio) == (0, 1)


def test_operacion_que_al_ponerse_al_dia_ya_no_escribe_suelta_el_turno(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="30")
    preparar(negocio, "b")
    a, b = negocio.equipos["a"], negocio.equipos["b"]
    b("parametro_si_falta", clave="unico")
    assert a("parametro_si_falta", clave="unico") == 2
    assert filas_de_turno(negocio) == (0, 0)


def test_turno_que_vence_siempre_termina_en_sin_turno_tras_cuatro_ejecuciones_y_no_guarda(negocio_de):
    negocio = negocio_de(TURNO_PLAZO="0.1")
    preparar(negocio, "b")
    lenta = negocio.enlazar("c", RETRASO="1")
    negocio.alcanzar_todos()
    a = negocio.equipos["a"]
    a("cobro", nombre="Ana", importe=100)
    alto = threading.Event()

    def sin_parar():
        while not alto.is_set():
            try:
                a("cobro", nombre="Ana", importe=100)
            except ErrorNodo:
                continue

    rapida = threading.Thread(target=sin_parar)
    rapida.start()
    try:
        with pytest.raises(ErrorNodo) as error:
            lenta("cobro", nombre="Ana", importe=100)
    finally:
        alto.set()
        rapida.join()
    assert error.value.tipo == "SinTurno" and lenta("estado")["ejecuciones"] == 4


@pytest.mark.skipif(not TURNOS_EN_CENTRAL, reason="Esta rama aún no trae el turno en Central (central/replica/turnos.py); la prueba corre al unir las ramas.")
def test_carga_sostenida_contra_central_de_verdad_con_una_computadora_muy_lenta(tmp_path):
    red = Red(tmp_path, computadoras=4)
    try:
        for nombre in "abcd":
            red.computadora(nombre, **({"RETRASO": "0.5"} if nombre == "d" else {}))
        for nombre, codigo in zip("abcd", red.central.codigos, strict=False):
            assert red.equipos[nombre]("activar", codigo=codigo) == "activada"
        red.equipos["a"]("iniciar")
        red.equipos["a"]("avisos")
        for nombre in "bcd":
            enlazar(red, "a", nombre)
        red.equipos["a"]("alta", nombre="Ana")
        red.alcanzados(*"abcd", seq=red.equipos["a"]("estado")["seq"])
        cobrar_a_la_vez(red, "abcd")
        red.alcanzados(*"abcd")
        volcado = red.volcados_iguales(*"abcd")
        assert len(volcado["cobros_pago"]) == 4 * 6
        assert sum(red.equipos[n]("estado")["ejecuciones"] for n in "abcd") <= 2 * 24
    finally:
        red.cerrar()
