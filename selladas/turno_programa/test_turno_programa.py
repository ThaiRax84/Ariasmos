"""Turno justo, zona programa: computadoras del programa en procesos contra la Central REAL (waitress).

Escritas contra el protocolo y los textos de DISENO-turno.md (§0 C1–C9, §4, §5) antes de que exista el código.
Ataques: contrato 5, 6 y 8; diseño 9, 10, 11 y 12.
"""
import hashlib
import random
import threading
import time

from nucleo import cifrado_enlace as cifrado

from .ayudas import (
    EN_TURNO,
    SEMILLA,
    TEXTO_INCIERTO,
    ErrorNodo,
    en_hilo,
    esperar,
    exigir_turno,
    ficha,
    pagos,
)

IMPORTES = [5000, 10000, 25000]
LENTO = 0.4
COBROS_LENTA = 6
MINIMO_RAPIDAS = 3
TOPE_RAPIDAS = 150
ANEXAR = "/v1/enlace/anexar"
TURNO = "/v1/enlace/turno"


def _negocio(red, nombres):
    red.encender(nombres[0])
    for nombre in nombres[1:]:
        red.enlazar(nombre)
    red.nodos[nombres[0]]("alta", nombre="Ana")
    red.alcanzar()


def _importes(azar, cuantos):
    return [azar.choice(IMPORTES) for _ in range(cuantos)]


def _carga(red, constantes, sostenida, cobros_constantes, azar, lento=None):
    """Cada computadora de `constantes` hace sus cobros; las de `sostenida` guardan sin parar hasta que aquellas terminan."""
    lento = lento or {}
    listas = {n: _importes(azar, TOPE_RAPIDAS) for n in [*constantes, *sostenida]}
    pendientes = threading.Semaphore(0)
    terminaron = threading.Event()
    hechos, errores = [], []

    def escribir(nombre):
        nodo = red.nodos[nombre]
        try:
            for i, importe in enumerate(listas[nombre]):
                if nombre in constantes and i == cobros_constantes:
                    break
                if nombre in sostenida and terminaron.is_set() and i >= MINIMO_RAPIDAS:
                    break
                hechos.append((nombre, nodo("cobro_contado", id=f"{nombre}-{i}", nombre="Ana", importe=importe, lento=lento.get(nombre, 0))))
        except ErrorNodo as error:
            errores.append((nombre, error.tipo, error.mensaje))
        finally:
            if nombre in constantes:
                pendientes.release()

    def vigilar():
        for _ in constantes:
            pendientes.acquire()
        terminaron.set()

    hilos = [threading.Thread(target=escribir, args=(n,)) for n in listas] + [threading.Thread(target=vigilar)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join(600)
    assert not any(h.is_alive() for h in hilos), "la carga no terminó"
    return hechos, errores


def _revisar_final(red, nombres, hechos):
    red.alcanzar(*nombres)
    volcado = red.iguales(*nombres)
    assert len(pagos(volcado)) == len(hechos), "cobros repetidos o perdidos"
    assert len(pagos(volcado)) == len(set(pagos(volcado)))
    cadena = red.cadena()
    cabeza = cifrado.huella(cadena[-1]).hex()
    for nombre in nombres:
        assert red.nodos[nombre]("estado")["cabeza"] == cabeza, nombre
    return volcado, cadena


# Ataque 8: seis escritores con carga sostenida, uno mucho más lento.
def test_seis_escritores_uno_lento_nadie_se_queda_sin_guardar(armar_red):
    azar = random.Random(SEMILLA)
    nombres = list("abcdef")
    red = armar_red(len(nombres))
    _negocio(red, nombres)
    lenta = azar.choice(nombres)
    rapidas = [n for n in nombres if n != lenta]

    hechos, errores = _carga(red, [lenta], rapidas, COBROS_LENTA, azar, lento={lenta: LENTO})

    assert not errores, f"computadoras que terminaron sin guardar: {errores[:6]}"
    assert sum(1 for n, _ in hechos if n == lenta) == COBROS_LENTA
    # J3: sin turnos vencidos, cada operación se ejecuta 2 veces como mucho (optimista + la del turno).
    excedidas = [(n, h) for n, h in hechos if h["ejecuciones"] > 2]
    assert not excedidas, excedidas[:6]
    _revisar_final(red, nombres, hechos)


# Ataques 5 y 11 (más 9): dos escritores sobre la misma base, con y sin turno; nunca dos confirmaciones.
def test_dos_escritores_misma_base_con_y_sin_turno_nunca_dos_confirmaciones(armar_red):
    azar = random.Random(SEMILLA)
    red = armar_red(3)
    _negocio(red, "abc")
    a, b, c = (red.nodos[n] for n in "abc")
    aceptadas = []

    for vuelta in range(4):
        red.alcanzar()
        base = a("estado")["seq"]
        assert b("estado")["seq"] == base
        ea, eb = a("sellar_vacia"), b("sellar_vacia")
        turno = exigir_turno(a("pedir_turno", ficha=ficha(azar)), "a")
        assert turno["cabeza"] == base

        # Con turno ajeno vigente, la entrada sin token sobre la misma base no entra; la del dueño sí.
        ordenes = [(b, {"entrada": eb}), (a, {"entrada": ea, "turno": turno["turno"]})]
        azar.shuffle(ordenes)
        cajas = []
        for nodo, datos in ordenes:
            cajas.append((nodo, en_hilo(nodo, "anexar_crudo", **datos)))
            time.sleep(azar.uniform(0, 0.02))
        respuestas = {nodo: esperar(caja) for nodo, caja in cajas}
        assert respuestas[a]["http"] == 200 and respuestas[a]["respuesta"]["estado"] == "aceptada", (vuelta, respuestas[a])
        assert respuestas[b]["http"] == 200 and respuestas[b]["respuesta"]["estado"] in (EN_TURNO, "base_vieja"), (vuelta, respuestas[b])
        if respuestas[b]["respuesta"]["estado"] == EN_TURNO:
            assert respuestas[b]["respuesta"]["seq"] == base
        aceptadas.append(ea)
        assert b("anexar_crudo", entrada=eb)["respuesta"]["estado"] == "base_vieja"

        # Ataque 11: reenviar lo ya guardado durante un turno ajeno dice `ya_estaba`, nunca `en_turno`.
        turno_c = exigir_turno(c("pedir_turno", ficha=ficha(azar)), "c")
        assert a("anexar_crudo", entrada=ea)["respuesta"]["estado"] == "ya_estaba"
        assert c("soltar_turno", turno=turno_c["turno"])["respuesta"].get("ok") is True

        # Con `base_vieja` el turno sigue: mientras tanto nadie entra sin él.
        vieja = b("sellar_vacia")
        a("alcanzar")
        nueva = a("sellar_vacia")
        turno_b = exigir_turno(b("pedir_turno", ficha=ficha(azar)), "b")
        assert b("anexar_crudo", entrada=vieja, turno=turno_b["turno"])["respuesta"]["estado"] == "base_vieja"
        assert a("anexar_crudo", entrada=nueva)["respuesta"]["estado"] == EN_TURNO
        assert b("soltar_turno", turno=turno_b["turno"])["respuesta"].get("ok") is True
        assert a("anexar_crudo", entrada=nueva)["respuesta"]["estado"] == "aceptada"
        aceptadas.append(nueva)

        cadena = red.cadena()
        for entrada in aceptadas:
            assert cadena.count(bytes.fromhex(entrada)) == 1
        assert bytes.fromhex(eb) not in cadena and bytes.fromhex(vieja) not in cadena

    red.alcanzar()
    red.iguales("a", "b", "c")


# Ataque 6: corte de red después de que Central aceptó la entrada con turno.
def test_corte_tras_aceptar_con_turno_reenvia_los_mismos_bytes_una_sola_entrada(armar_red):
    azar = random.Random(SEMILLA)
    red = armar_red(2)
    _negocio(red, "ab")
    a, b = red.nodos["a"], red.nodos["b"]
    hechos = []

    for vuelta in range(3):
        a("alcanzar")
        a("armar", choque=1, cortar_con_turno=1)
        desde = len(a("bitacora"))
        error = None
        try:
            a("cobro_contado", id=f"corte-{vuelta}", nombre="Ana", importe=azar.choice(IMPORTES))
        except ErrorNodo as e:
            error = e
        bitacora = a("bitacora")[desde:]
        turnos = [r for r in bitacora if r["ruta"] == TURNO]
        assert turnos, "tras llegar tarde el programa no pidió turno (POST /v1/enlace/turno)"
        assert all(t["http"] == 200 for t in turnos), turnos
        cortadas = [r for r in bitacora if r.get("cortada")]
        assert len(cortadas) == 1 and cortadas[0]["estado"] == "aceptada", bitacora
        assert error is not None and error.tipo == "SinCentral" and TEXTO_INCIERTO in error.mensaje, error
        assert a("estado")["pendiente"]
        assert a("ejecuciones", id=f"corte-{vuelta}") == 2

        assert a("resolver") == "entro"
        reenvios = [r for r in a("bitacora")[desde:] if r["ruta"] == ANEXAR and r["momento"] > cortadas[0]["momento"]]
        assert reenvios and all(r["adjunto"] == cortadas[0]["adjunto"] for r in reenvios), "el reenvío no son los mismos bytes"
        assert not a("estado")["pendiente"]
        hechos.append(cortadas[0])

        # El turno ya pasó: la otra computadora guarda sin quedarse atorada.
        hechos.append(b("cobro_contado", id=f"despues-{vuelta}", nombre="Ana", importe=azar.choice(IMPORTES)))

    _, cadena = _revisar_final(red, ["a", "b"], hechos)
    huellas = [hashlib.sha256(e).hexdigest() for e in cadena]
    for cortada in hechos[::2]:
        assert huellas.count(cortada["adjunto"]) == 1


# Ataque 10 (caso C4 del diseño): respuesta incierta y después `en_turno`; nunca «no se guardó» de algo que entra.
def test_respuesta_incierta_y_en_turno_no_declara_no_guardado_lo_que_entra(armar_red):
    azar = random.Random(SEMILLA)
    red = armar_red(2)
    _negocio(red, "ab")
    a, b = red.nodos["a"], red.nodos["b"]

    a("armar", demorar=1)
    try:
        a("cobro_contado", id="demorado", nombre="Ana", importe=azar.choice(IMPORTES))
        raise AssertionError("la petición demorada no dejó el cobro en duda")
    except ErrorNodo as error:
        assert error.tipo == "SinCentral" and TEXTO_INCIERTO in error.mensaje, error.respuesta
    (demorada,) = a("demoradas")
    assert demorada["ruta"] == ANEXAR and a("estado")["pendiente"]
    original = [r for r in a("bitacora") if r["ruta"] == ANEXAR][-1]["adjunto"]
    largo = len(red.cadena())

    turno_b = exigir_turno(b("pedir_turno", ficha=ficha(azar)), "b")
    resolver = en_hilo(a, "resolver")
    time.sleep(1.0)
    # La petición original llega mientras el turno es de b: no entra.
    http, respuesta = red.entregar(demorada)
    assert http == 200 and respuesta.get("estado") == EN_TURNO, (http, respuesta)
    assert len(red.cadena()) == largo
    # b suelta sin anexar: la base sigue viva y la entrada todavía puede entrar.
    assert b("soltar_turno", turno=turno_b["turno"])["respuesta"].get("ok") is True

    resultado = esperar(resolver)
    assert resultado == "entro", f"el programa dijo «{resultado}» de un cobro cuya base seguía viva"
    bitacora = a("bitacora")
    en_turno = [i for i, r in enumerate(bitacora) if r["ruta"] == ANEXAR and r.get("estado") == EN_TURNO]
    assert en_turno, "el reenvío nunca vio `en_turno`: no se probó el caso C4"
    assert any(r["ruta"] == TURNO for r in bitacora[en_turno[0]:]), "tras `en_turno` al resolver, no pidió turno"

    volcado, cadena = _revisar_final(red, ["a", "b"], [original])
    assert [hashlib.sha256(e).hexdigest() for e in cadena].count(original) == 1
    assert len(pagos(volcado)) == 1


# Ataque 12 (C2): dos escrituras a la vez desde la misma computadora (ventana y trabajador) no se sacan de la fila.
def test_ventana_y_trabajador_de_la_misma_computadora_no_se_sacan_de_la_fila(armar_red):
    azar = random.Random(SEMILLA)
    red = armar_red(2)
    _negocio(red, "ab")
    red.gemela("a2", de="a")
    a, a2, b = red.nodos["a"], red.nodos["a2"], red.nodos["b"]
    assert a2("estado")["seq"] == a("estado")["seq"]

    turno_b = exigir_turno(b("pedir_turno", ficha=ficha(azar)), "b")
    ventana = en_hilo(a, "pedir_turno", ficha=ficha(azar))
    time.sleep(0.5)
    trabajador = en_hilo(a2, "pedir_turno", ficha=ficha(azar))
    time.sleep(0.5)
    assert b("soltar_turno", turno=turno_b["turno"])["respuesta"].get("ok") is True
    turno_ventana = exigir_turno(esperar(ventana), "la ventana")
    assert a("soltar_turno", turno=turno_ventana["turno"])["respuesta"].get("ok") is True
    turno_trabajador = exigir_turno(esperar(trabajador), "el trabajador")
    assert turno_trabajador["turno"] != turno_ventana["turno"]
    assert a2("soltar_turno", turno=turno_trabajador["turno"])["respuesta"].get("ok") is True

    hechos, errores = _carga(red, ["a", "a2"], ["b"], 6, azar)
    assert not errores, f"escrituras que terminaron en error: {errores[:6]}"
    _revisar_final(red, ["a", "b"], hechos)
