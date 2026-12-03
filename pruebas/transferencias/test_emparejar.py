from datetime import date

import pytest

from muestras import una_matricula
from nucleo import matricula as generador, reparto
from transferencias import emparejar as e

A, B, C, E = (una_matricula(c) for c in ("123456", "234567", "345678", "567890"))
ANA = e.Alumno(1, A, "Ana López", familia=100)
BETO = e.Alumno(2, B, "Beto López", familia=100)
CARLA = e.Alumno(3, C, "Carla Ruiz")
EVA = e.Alumno(5, E, "Eva Soto", familia=200, activo=False)
ALUMNOS = (ANA, BETO, CARLA, EVA)
PENDIENTES = (
    reparto.Pendiente(10, 1, 200000, date(2026, 11, 1)),
    reparto.Pendiente(11, 1, 20000, date(2026, 11, 5), es_recargo=True),
    reparto.Pendiente(12, 1, 150000, date(2026, 12, 1)),
    reparto.Pendiente(20, 2, 100000, date(2026, 11, 10)),
    reparto.Pendiente(30, 3, 300000, date(2026, 12, 1)),
)
CUENTA = "012180001122334455"


def datos(reglas=(), **ajustes):
    return e.datos_en_memoria(ALUMNOS, reglas, PENDIENTES, **ajustes)


def test_matriculas_de_prueba_validas():
    assert all(generador.es_valida(m) for m in (A, B, C, E))


def test_referencia_es_matricula():
    r = e.emparejar(370000, A, "", "", datos())
    assert (r.certeza, r.evidencia, r.alumno, r.aplicar) == (e.ALTA, e.POR_REFERENCIA, ANA, True)
    assert r.motivo == f"La referencia {A} es la {{matricula_min}} de Ana López."
    assert r.coincide_importe


def test_matricula_en_el_concepto_pesa_igual():
    r = e.emparejar(370000, "", f"COLEGIATURA {A}", "", datos())
    assert (r.certeza, r.evidencia, r.alumno) == (e.ALTA, e.POR_CONCEPTO, ANA)
    assert e.emparejar(1000, "", f"mat:{A[:3]}-{A[3:]}", "", datos()).alumno == ANA


def test_referencia_y_concepto_iguales():
    assert e.emparejar(1000, A, f"pago {A}", "", datos()).certeza == e.ALTA


@pytest.mark.parametrize("referencia, concepto, alternativa, misma", [(A, f"pago {C}", CARLA, False), (A, f"pago {B}", BETO, True), ("", f"{A} y {C}", CARLA, False)])
def test_dos_matriculas_distintas_no_se_aplican(referencia, concepto, alternativa, misma):
    r = e.emparejar(1000, referencia, concepto, "", datos())
    assert (r.certeza, r.evidencia, r.alumno, r.alternativas, r.aplicar) == (e.MEDIA, e.VARIAS, ANA, (alternativa,), False)
    assert ("; son de la misma {familia_min}" in r.motivo) == misma


def test_referencia_rellena_con_ceros_y_longitud_del_negocio():
    corta = una_matricula("4321")
    alumno = e.Alumno(9, corta, "Zoe")
    d = e.datos_en_memoria((alumno,), longitud=5)
    assert e.emparejar(100, "00" + corta, "", "", d).alumno == alumno
    larga = una_matricula("1234567")
    alumno = e.Alumno(8, larga, "Yara")
    d = e.datos_en_memoria((alumno,), longitud=8)
    truncada = e.emparejar(100, larga[:7], "", "", d)
    assert (truncada.certeza, truncada.evidencia, truncada.alumno) == (e.MEDIA, e.POR_PARECIDA, alumno)
    assert e.emparejar(100, "", f"pago {larga}", "", d).alumno == alumno


def test_matricula_incrustada_o_con_error_solo_se_sugiere():
    incrustada = e.emparejar(1000, "", f"9{A}1", "", datos())
    assert (incrustada.certeza, incrustada.evidencia, incrustada.alumno) == (e.MEDIA, e.POR_PARECIDA, ANA)
    error = A[:-1] + str((int(A[-1]) + 1) % 10)
    assert not generador.es_valida(error)
    sugerida = e.emparejar(1000, error, "", "", datos())
    assert (sugerida.certeza, sugerida.alumno) == (e.MEDIA, ANA)


def test_cuenta_de_otra_familia_contradice():
    reglas = (e.Regla(CUENTA, titular=3, confirmaciones=5),)
    r = e.emparejar(1000, A, "", CUENTA, datos(reglas))
    assert (r.certeza, r.evidencia, r.alumno, r.alternativas) == (e.MEDIA, e.CONTRADICCION, ANA, (CARLA,))


def test_cuenta_de_la_misma_familia_no_contradice():
    reglas = (e.Regla(CUENTA, titular=2, familia=100, confirmaciones=1),)
    assert e.emparejar(1000, "", f"pago {A}", CUENTA, datos(reglas)).certeza == e.ALTA


def test_cuenta_ligada_a_una_familia_sin_titular_vigente():
    reglas = (e.Regla(CUENTA, titular=99, familia=100, confirmaciones=5),)
    r = e.emparejar(1000, "", f"pago {C}", CUENTA, datos(reglas))
    assert r.evidencia == e.CONTRADICCION
    sin_matricula = e.emparejar(1000, "", "", CUENTA, datos(reglas))
    assert (sin_matricula.certeza, sin_matricula.evidencia, sin_matricula.alumno, sin_matricula.alternativas) == (e.MEDIA, e.POR_CUENTA, ANA, (BETO,))


@pytest.mark.parametrize(
    "confirmaciones, solo, monto, certeza",
    [(3, True, 300000, e.ALTA), (3, False, 300000, e.MEDIA), (1, True, 300000, e.MEDIA), (3, True, 123400, e.MEDIA)],
)
def test_solo_por_cuenta(confirmaciones, solo, monto, certeza):
    reglas = (e.Regla(CUENTA, titular=3, confirmaciones=confirmaciones),)
    r = e.emparejar(monto, "", "PAGO", CUENTA, datos(reglas, aplicar_solo_por_pagador=solo))
    assert (r.certeza, r.evidencia, r.alumno) == (certeza, e.POR_CUENTA, CARLA)
    assert "•••• 4455" in r.motivo


def test_sin_evidencia_queda_por_revisar():
    r = e.emparejar(1000, "", "colegiatura diciembre", "999", datos())
    assert (r.certeza, r.evidencia, r.alumno, r.aplicar, r.partes) == (e.NINGUNA, e.SIN_EVIDENCIA, None, False, ())


def test_reparto_igual_al_del_programa_y_excedente_a_hermanos_y_saldo_a_favor():
    r = e.emparejar(500000, A, "", "", datos())
    esperadas, resto = reparto.repartir(500000, list(PENDIENTES[:4]), 1, [1, 2], reparto.ORDEN_POR_DEFECTO)
    assert r.partes == tuple(esperadas) and r.saldo_a_favor == resto == 30000
    assert [p.cargo for p in r.partes] == [11, 10, 12, 20]
    otro_orden = e.emparejar(500000, A, "", "", datos(orden=("vencimiento", "recargos", "prioridad")))
    assert [p.cargo for p in otro_orden.partes] == [10, 11, 12, 20]


def test_sin_cargos_todo_queda_a_favor():
    r = e.emparejar(1000, E, "", "", datos())
    assert r.alumno == EVA and not r.alumno.activo and r.partes == () and r.saldo_a_favor == 1000


def test_textos_sin_banxico():
    casos = [e.emparejar(1000, A, f"pago {C}", "", datos()), e.emparejar(1000, "", "", "", datos()), e.emparejar(1000, A, "", "", datos())]
    assert not any("banxico" in c.motivo.lower() for c in casos)


def test_aprender_cuenta_solo_tras_aplicacion_confirmada():
    alta = e.emparejar(1000, "", f"pago {A}", CUENTA, datos())
    nueva = e.aprender(None, CUENTA, ANA, alta, e.AUTOMATICA)
    assert nueva == e.Regla(CUENTA, 1, 100, 1)
    assert e.aprender(nueva, CUENTA, ANA, alta, e.AUTOMATICA).confirmaciones == 2
    assert e.aprender(e.Regla(CUENTA, 2, 100, 4), CUENTA, ANA, alta, e.RECEPCION) == e.Regla(CUENTA, 1, 100, 5)
    assert e.aprender(e.Regla(CUENTA, 3, None, 4), CUENTA, ANA, alta, e.RECEPCION) == e.Regla(CUENTA, 1, 100, 1)
    media = e.emparejar(1000, A, f"pago {C}", CUENTA, datos())
    assert e.aprender(None, CUENTA, ANA, media, e.AUTOMATICA) is None
    assert e.aprender(None, CUENTA, ANA, media, e.RECEPCION) == e.Regla(CUENTA, 1, 100, 1)
    por_cuenta = e.emparejar(300000, "", "", CUENTA, datos((e.Regla(CUENTA, 3, None, 3),), aplicar_solo_por_pagador=True))
    assert por_cuenta.aplicar and e.aprender(e.Regla(CUENTA, 3, None, 3), CUENTA, CARLA, por_cuenta, e.AUTOMATICA) is None
    assert e.aprender(None, "", ANA, alta, e.RECEPCION) is None
    assert e.aprender(None, CUENTA, ANA, alta, "otro") is None
