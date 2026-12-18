import base64
import http.client
import itertools
import json
import random
import threading
import time
from datetime import timedelta

import pytest
import waitress
from django.core.wsgi import get_wsgi_application
from emision import reloj
from emision import servicios as emision
from emision.models import Ajuste, Rechazo
from replica import formato, turnos
from replica.fila import AJENO, LIBRE, PROPIO, Fila, Peticion
from replica.models import Enlace, Entrada
from test_replica import (
    RUTA,
    Cadena,
    Equipo,
    admitir,
    creacion,
    foto,
    negocio_pagado,
)

FICHA = "a" * 32
PLAZO_FILA = 10
LIMITES = turnos.Limites(plazo=5, espera=12, maximo=6, por_equipo=2)


@pytest.fixture(autouse=True)
def turnos_limpios(transactional_db):
    yield
    for enlace in list(turnos._enlaces.values()):
        with enlace.condicion:
            enlace.fila.espera, enlace.fila.turno = [], None
            enlace.fila.veces.clear()
            enlace.condicion.notify_all()
    esperar_a(lambda: turnos._esperando == 0)
    for llamada in LLAMADAS:
        llamada.join(20)
    LLAMADAS.clear()
    turnos._enlaces.clear()


@pytest.fixture(scope="module")
def servidor():
    servidor = waitress.create_server(
        get_wsgi_application(), host="127.0.0.1", port=0, threads=8
    )
    threading.Thread(target=servidor.run, daemon=True).start()
    return servidor


def esperar_a(condicion, segundos=10.0):
    limite = time.monotonic() + segundos
    while not condicion():
        assert time.monotonic() < limite, "la prueba esperó demasiado"
        time.sleep(0.001)


LLAMADAS = []


class Llamada(threading.Thread):
    def __init__(self, servidor, equipo, accion, datos=None, adjunto=None):
        super().__init__(daemon=True)
        self.puerto = servidor.effective_port
        self.accion = accion
        self.cuerpo = equipo.cuerpo(f"enlace_{accion}", datos or {}, adjunto)
        self.estado = self.datos = None
        LLAMADAS.append(self)
        self.start()

    def run(self):
        inicio = time.monotonic()
        conexion = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=30)
        conexion.request(
            "POST",
            f"{RUTA}{self.accion}",
            self.cuerpo,
            {"Content-Type": "application/json", "Host": "testserver"},
        )
        respuesta = conexion.getresponse()
        self.estado, texto = respuesta.status, respuesta.read()
        assert self.estado < 500, texto[-600:]
        self.datos = {k: v for k, v in json.loads(texto).items() if k != "acuse"}
        self.tardo = time.monotonic() - inicio

    def resultado(self, segundos=20):
        self.join(segundos)
        assert not self.is_alive(), "Central no contestó"
        return self.estado, self.datos


def llamar(servidor, equipo, accion, datos=None, adjunto=None):
    return Llamada(servidor, equipo, accion, datos, adjunto).resultado()


@pytest.fixture
def armar(transactional_db):
    def construir(cuantos):
        Ajuste.objects.update_or_create(clave="equipos_maximo", defaults={"valor": 8})
        negocio = emision.crear_negocio(
            "Negocio de turnos", instalaciones=cuantos + 3, equipos=cuantos
        )
        emision.registrar_pago(negocio, reloj.ahora().date() + timedelta(days=90))
        cadena = Cadena(negocio)
        principal = Equipo(negocio)
        genesis = cadena.entrada(formato.GENESIS)
        assert (
            principal.enlace(
                "crear", adjunto=creacion(genesis, foto(negocio))
            ).status_code
            == 200
        )
        cadena.avanzar(genesis)
        equipos = [principal]
        for numero in range(1, cuantos):
            nuevo = Equipo(negocio)
            admitir(principal, nuevo, f"{numero:032x}")
            equipos.append(nuevo)
        return negocio, cadena, equipos

    return construir


def fila_de(negocio):
    return turnos._de(Enlace.objects.get(negocio=negocio).pk).fila


def pedir_turno(servidor, equipo, ficha=FICHA):
    return Llamada(servidor, equipo, "turno", {"ficha": ficha})


def anexar_con(servidor, cadena, equipo, token=None, marca="x"):
    entrada = cadena.entrada(marca=marca)
    datos = {} if token is None else {"turno": token}
    estado, cuerpo = llamar(servidor, equipo, "anexar", datos, entrada)
    assert estado == 200
    if cuerpo["estado"] == "aceptada":
        cadena.avanzar(entrada)
    return cuerpo


def cabeza_de(negocio):
    return Enlace.objects.get(negocio=negocio).cabeza_seq


def tomar_turno_ya(servidor, equipo, ficha=FICHA):
    estado, cuerpo = llamar(servidor, equipo, "turno", {"ficha": ficha})
    assert (estado, cuerpo["estado"]) == (200, "tuyo")
    return cuerpo


def test_orden_de_llegada_con_cuatro_instalaciones(servidor, armar):
    negocio, cadena, equipos = armar(4)
    a = tomar_turno_ya(servidor, equipos[0])
    assert (a["cabeza"], a["plazo"]) == (1, 5) and len(a["turno"]) == 32
    esperando = []
    for lugar, equipo in enumerate(equipos[1:], 1):
        esperando.append(pedir_turno(servidor, equipo))
        esperar_a(lambda: len(fila_de(negocio).espera) == lugar)
    token = a["turno"]
    for lugar, llamada in enumerate(esperando):
        assert (
            anexar_con(servidor, cadena, equipos[lugar], token)["estado"] == "aceptada"
        )
        estado, cuerpo = llamada.resultado()
        assert (estado, cuerpo["estado"], cuerpo["cabeza"]) == (200, "tuyo", lugar + 2)
        assert all(r.is_alive() for r in esperando[lugar + 1 :])
        token = cuerpo["turno"]
    assert anexar_con(servidor, cadena, equipos[3], token)["estado"] == "aceptada"
    assert cabeza_de(negocio) == 5


def test_anexar_sin_token_durante_un_turno_es_en_turno_y_con_token_pasa_al_siguiente(
    servidor, armar
):
    negocio, cadena, equipos = armar(3)
    a = tomar_turno_ya(servidor, equipos[0])
    siguiente = pedir_turno(servidor, equipos[1])
    esperar_a(lambda: len(fila_de(negocio).espera) == 1)
    for token in (None, "0" * 32):
        assert anexar_con(servidor, cadena, equipos[2], token) == {
            "estado": "en_turno",
            "seq": 1,
        }
    assert cabeza_de(negocio) == 1
    assert anexar_con(servidor, cadena, equipos[0], a["turno"])["estado"] == "aceptada"
    assert siguiente.resultado()[1]["estado"] == "tuyo"
    assert anexar_con(servidor, cadena, equipos[2])["estado"] == "en_turno"


def test_veredictos_definitivos_ganan_a_en_turno(servidor, armar):
    negocio, cadena, equipos = armar(3)
    guardada = cadena.entrada(marca="g")
    assert (
        llamar(servidor, equipos[0], "anexar", {}, guardada)[1]["estado"] == "aceptada"
    )
    cadena.avanzar(guardada)
    a = tomar_turno_ya(servidor, equipos[1])
    estado, cuerpo = llamar(servidor, equipos[2], "anexar", {}, guardada)
    assert (cuerpo["estado"], cuerpo["seq"]) == ("ya_estaba", 2)
    vieja = Cadena(negocio).entrada(marca="v")
    estado, cuerpo = llamar(servidor, equipos[2], "anexar", {}, vieja)
    assert (cuerpo["estado"], cuerpo["seq"]) == ("base_vieja", 2)
    estado, cuerpo = llamar(
        servidor, equipos[1], "anexar", {"turno": a["turno"]}, vieja
    )
    assert (cuerpo["estado"], cuerpo["seq"]) == ("base_vieja", 2)
    assert anexar_con(servidor, cadena, equipos[2])["estado"] == "en_turno"
    assert anexar_con(servidor, cadena, equipos[1], a["turno"])["estado"] == "aceptada"


def test_turno_que_vence_pasa_al_siguiente(servidor, armar):
    negocio, cadena, equipos = armar(3)
    Ajuste.objects.create(clave="turno_plazo", valor=2)
    muerto = tomar_turno_ya(servidor, equipos[0])
    siguiente = pedir_turno(servidor, equipos[1])
    estado, cuerpo = siguiente.resultado()
    assert cuerpo["estado"] == "tuyo" and 1.8 <= siguiente.tardo <= 3.5, siguiente.tardo
    assert cuerpo["plazo"] == 2
    assert (
        anexar_con(servidor, cadena, equipos[0], muerto["turno"])["estado"]
        == "en_turno"
    )
    assert (
        anexar_con(servidor, cadena, equipos[1], cuerpo["turno"])["estado"]
        == "aceptada"
    )


def test_soltar_pasa_al_siguiente_y_un_token_ajeno_no_hace_nada(servidor, armar):
    negocio, cadena, equipos = armar(3)
    a = tomar_turno_ya(servidor, equipos[0])
    siguiente = pedir_turno(servidor, equipos[1])
    esperar_a(lambda: len(fila_de(negocio).espera) == 1)
    assert llamar(servidor, equipos[2], "turno_soltar", {"turno": "0" * 32})[1]["ok"]
    assert siguiente.is_alive()
    assert (
        llamar(servidor, equipos[2], "turno_soltar", {"turno": a["turno"]})[1]["ok"]
        is True
    )
    assert siguiente.resultado()[1]["estado"] == "tuyo"
    assert llamar(servidor, equipos[0], "turno_soltar", {"turno": a["turno"]})[1]["ok"]
    assert anexar_con(servidor, cadena, equipos[2])["estado"] == "en_turno"


def test_la_misma_ficha_reemplaza_a_su_espera_y_la_tercera_ficha_es_ocupado(
    servidor, armar
):
    negocio, cadena, equipos = armar(3)
    a = tomar_turno_ya(servidor, equipos[0])
    primera = pedir_turno(servidor, equipos[1], "1" * 32)
    esperar_a(lambda: len(fila_de(negocio).espera) == 1)
    segunda = pedir_turno(servidor, equipos[1], "1" * 32)
    assert (
        primera.resultado()[1] == {**primera.datos}
        and primera.datos["estado"] == "ocupado"
    )
    otra = pedir_turno(servidor, equipos[1], "2" * 32)
    esperar_a(lambda: len(fila_de(negocio).espera) == 2)
    tercera = llamar(servidor, equipos[1], "turno", {"ficha": "3" * 32})
    assert tercera[1]["estado"] == "ocupado"
    assert segunda.is_alive() and otra.is_alive()
    llamar(servidor, equipos[0], "turno_soltar", {"turno": a["turno"]})
    assert segunda.resultado()[1]["estado"] == "tuyo"
    assert [p.ficha for p in fila_de(negocio).espera] == ["2" * 32]


def test_quitar_a_quien_tiene_el_turno_y_a_quien_espera(servidor, armar):
    negocio, cadena, equipos = armar(4)
    asignado = tomar_turno_ya(servidor, equipos[1])
    espera_c = pedir_turno(servidor, equipos[2])
    esperar_a(lambda: len(fila_de(negocio).espera) == 1)
    espera_d = pedir_turno(servidor, equipos[3])
    esperar_a(lambda: len(fila_de(negocio).espera) == 2)
    assert llamar(servidor, equipos[0], "quitar", {"instalacion": equipos[1].huella})[
        1
    ]["ok"]
    assert espera_c.resultado()[1]["estado"] == "tuyo"
    assert llamar(servidor, equipos[0], "quitar", {"instalacion": equipos[3].huella})[
        1
    ]["ok"]
    assert espera_d.resultado()[0] == 403
    assert anexar_con(servidor, cadena, equipos[0])["estado"] == "en_turno"
    assert (
        llamar(servidor, equipos[1], "turno_soltar", {"turno": asignado["turno"]})[0]
        == 403
    )


def test_tope_de_esperando_en_todo_central_es_ocupado_sin_contar_como_rechazo(
    servidor, armar
):
    negocio, cadena, equipos = armar(4)
    Ajuste.objects.create(clave="turnos_maximo", valor=1)
    tomar_turno_ya(servidor, equipos[0])
    espera = pedir_turno(servidor, equipos[1])
    esperar_a(lambda: turnos._esperando == 1)
    for _ in range(35):
        estado, cuerpo = llamar(servidor, equipos[2], "turno", {"ficha": FICHA})
        assert (estado, cuerpo["estado"]) == (200, "ocupado")
    assert turnos._esperando == 1 and len(fila_de(negocio).espera) == 1
    assert Rechazo.objects.count() == 0
    assert espera.is_alive()


def test_espera_agotada_es_ocupado_y_sale_de_la_fila(servidor, armar):
    negocio, cadena, equipos = armar(3)
    Ajuste.objects.create(clave="turno_espera", valor=2)
    tomar_turno_ya(servidor, equipos[0])
    espera = pedir_turno(servidor, equipos[1])
    estado, cuerpo = espera.resultado()
    assert (estado, cuerpo["estado"]) == (200, "ocupado")
    assert 1.8 <= espera.tardo <= 3.5, espera.tardo
    assert fila_de(negocio).espera == [] and turnos._esperando == 0
    assert Rechazo.objects.count() == 0


def test_rutas_de_turno_cerradas_a_quien_no_esta_admitido(servidor, armar):
    negocio, cadena, equipos = armar(2)
    Ajuste.objects.create(clave="rechazos_por_hora", valor=1000)
    ajena = Equipo(negocio_pagado("Otro negocio"))
    sin_admitir = Equipo(negocio)
    revocada = Equipo(negocio)
    emision.revocar(negocio, revocada.huella, False)
    a = tomar_turno_ya(servidor, equipos[0])
    for equipo in (ajena, sin_admitir, revocada):
        assert llamar(servidor, equipo, "turno", {"ficha": FICHA})[0] == 403
        assert llamar(servidor, equipo, "turno_soltar", {"turno": a["turno"]})[0] == 403
    assert anexar_con(servidor, cadena, equipos[1])["estado"] == "en_turno"
    assert turnos._de(Enlace.objects.get().pk).fila.turno.token == a["turno"]


@pytest.mark.parametrize(
    "accion, datos",
    [
        ("turno", {"ficha": "mal"}),
        ("turno", {"ficha": "A" * 32}),
        ("turno", {"ficha": FICHA, "otro": 1}),
        ("turno", {}),
        ("turno_soltar", {"turno": "mal"}),
        ("turno_soltar", {"turno": 5}),
    ],
)
def test_datos_invalidos_en_las_rutas_de_turno(servidor, armar, accion, datos):
    negocio, cadena, equipos = armar(2)
    assert llamar(servidor, equipos[0], accion, datos)[0] == 400
    assert turnos._enlaces == {}


def test_anexar_con_turno_mal_formado_se_rechaza(servidor, armar):
    negocio, cadena, equipos = armar(2)
    for token in ("mal", 7):
        estado, _ = llamar(
            servidor, equipos[0], "anexar", {"turno": token}, cadena.entrada()
        )
        assert estado == 400
    assert cabeza_de(negocio) == 1


def test_reinicio_de_central_un_token_viejo_vale_lo_mismo_que_no_traer_token(
    servidor, armar
):
    negocio, cadena, equipos = armar(2)
    viejo = tomar_turno_ya(servidor, equipos[0])
    turnos._enlaces.clear()
    assert (
        anexar_con(servidor, cadena, equipos[1], viejo["turno"])["estado"] == "aceptada"
    )


def test_un_token_de_otro_enlace_no_vale(servidor, armar):
    negocio, cadena, equipos = armar(2)
    tomar_turno_ya(servidor, equipos[0])
    ajeno = turnos.pedir(10**6, 1, FICHA, LIMITES)
    assert anexar_con(servidor, cadena, equipos[1], ajeno.token)["estado"] == "en_turno"


class Cliente:
    def __init__(self, servidor, negocio, equipo, retraso=0.0):
        self.servidor, self.negocio, self.equipo, self.retraso = (
            servidor,
            negocio,
            equipo,
            retraso,
        )
        self.seq, self.previo = 1, None
        self.ejecuciones = []
        self.errores = []

    def actualizar(self):
        estado, cuerpo = llamar(
            self.servidor,
            self.equipo,
            "entradas",
            {"desde": self.seq + 1, "limite": 500},
        )
        for texto in cuerpo["entradas"]:
            contenido = base64.b64decode(texto)
            self.seq += 1
            self.previo = formato.huella(contenido)

    def entrada(self, marca):
        cadena = Cadena(self.negocio)
        cadena.seq, cadena.previo = self.seq, self.previo
        return cadena.entrada(marca=marca)

    def anexar(self, marca, token=None):
        entrada = self.entrada(marca)
        time.sleep(self.retraso)
        datos = {} if token is None else {"turno": token}
        estado, cuerpo = llamar(self.servidor, self.equipo, "anexar", datos, entrada)
        if cuerpo["estado"] == "aceptada":
            self.seq, self.previo = self.seq + 1, formato.huella(entrada)
        return cuerpo["estado"]

    def guardar(self, marca):
        ejecuciones = 1
        if self.anexar(marca) != "aceptada":
            estado, turno = llamar(
                self.servidor,
                self.equipo,
                "turno",
                {"ficha": f"{random.getrandbits(128):032x}"},
            )
            assert turno["estado"] == "tuyo", turno
            self.actualizar()
            ejecuciones += 1
            resultado = self.anexar(marca, turno["turno"])
            assert resultado == "aceptada", resultado
        self.ejecuciones.append(ejecuciones)

    def trabajar(self, cuantas, nombre):
        try:
            for numero in range(cuantas):
                self.guardar(f"{nombre}{numero}")
        except Exception as error:
            self.errores.append(error)


def correr_carga(servidor, armar, cuantos, cada_uno, retrasos=None):
    negocio, cadena, equipos = armar(cuantos)
    estado, cuerpo = llamar(servidor, equipos[0], "entradas", {"desde": 1, "limite": 1})
    previo = formato.huella(base64.b64decode(cuerpo["entradas"][0]))
    clientes = []
    for numero, equipo in enumerate(equipos):
        cliente = Cliente(servidor, negocio, equipo, (retrasos or {}).get(numero, 0.0))
        cliente.seq, cliente.previo = 1, previo
        clientes.append(cliente)
    hilos = [
        threading.Thread(target=c.trabajar, args=(cada_uno, f"e{i}-"), daemon=True)
        for i, c in enumerate(clientes)
    ]
    [h.start() for h in hilos]
    [h.join(120) for h in hilos]
    assert not any(h.is_alive() for h in hilos)
    assert [e for c in clientes for e in c.errores] == []
    comprobar_bitacora(negocio, cuantos * cada_uno)
    return clientes


def comprobar_bitacora(negocio, esperadas):
    guardadas = list(
        Entrada.objects.filter(enlace__negocio=negocio)
        .order_by("seq")
        .values_list("seq", "contenido")
    )
    assert [s for s, _ in guardadas] == list(range(1, esperadas + 2))
    marcas = [
        bytes(c)[formato.ENCABEZADO.size :][:16].rstrip(b"\0") for _, c in guardadas[1:]
    ]
    assert len(set(marcas)) == esperadas


@pytest.mark.parametrize("cuantos", [2, 3, 4, 5, 6])
def test_carga_sostenida_nadie_queda_sin_guardar_y_dos_ejecuciones_a_lo_mas(
    servidor, armar, cuantos
):
    clientes = correr_carga(servidor, armar, cuantos, 15)
    assert max(e for c in clientes for e in c.ejecuciones) <= 2
    assert sum(len(c.ejecuciones) for c in clientes) == 15 * cuantos
    assert turnos._esperando == 0


def test_una_computadora_mucho_mas_lenta_guarda_todo(servidor, armar):
    clientes = correr_carga(servidor, armar, 4, 12, retrasos={3: 0.05})
    assert max(e for c in clientes for e in c.ejecuciones) <= 2
    assert len(clientes[3].ejecuciones) == 12


class Pide(threading.Thread):
    def __init__(self, instalacion, ficha="1", enlace="n", limites=LIMITES):
        super().__init__(daemon=True)
        self.argumentos = (enlace, instalacion, ficha, limites)
        self.turno = self.error = None
        self.inicio = time.monotonic()
        self.start()

    def run(self):
        try:
            self.turno = turnos.pedir(*self.argumentos)
        except turnos.Ocupado as error:
            self.error = str(error)
        self.tardo = time.monotonic() - self.inicio


def en_fila(enlace="n"):
    return len(turnos._de(enlace).fila.espera)


def formar(nombres, **opciones):
    hilos = []
    for i, nombre in enumerate(nombres):
        hilos.append(Pide(nombre, **opciones))
        esperar_a(lambda: en_fila() == i or (i == 0 and hilos[0].turno))
    return hilos


def anexar_falso(permitido):
    return {"estado": "aceptada" if permitido else "en_turno", "seq": 0}


def test_el_dueno_muere_y_el_siguiente_pasa_al_vencer_el_plazo():
    corto = turnos.Limites(plazo=0.3, espera=5, maximo=6, por_equipo=2)
    a, b = formar("ab", limites=corto)
    b.join(2)
    assert b.turno is not None and 0.25 <= b.tardo <= 0.6, b.tardo


def test_espera_agotada_sale_de_la_fila():
    corto = turnos.Limites(plazo=5, espera=0.2, maximo=6, por_equipo=2)
    a, b = formar("ab", limites=corto)
    b.join(2)
    assert b.error == "espera" and 0.18 <= b.tardo <= 0.5
    assert en_fila() == 0 and turnos._esperando == 0


def test_cupo_de_central_vale_para_todos_los_negocios_juntos():
    dos = turnos.Limites(plazo=5, espera=12, maximo=2, por_equipo=2)
    formar("abc", limites=dos)
    Pide("x", enlace="otro", limites=dos).join(1)
    tarde = Pide("y", enlace="otro", limites=dos)
    tarde.join(1)
    assert tarde.error == "cupo_de_central" and turnos._esperando == 2
    assert turnos._de("otro").fila.espera == []


def test_quien_espera_despierta_solo_por_un_suceso():
    corto = turnos.Limites(plazo=0.4, espera=5, maximo=6, por_equipo=2)
    formar("a", limites=corto)
    condicion = turnos._de("n").condicion
    despertares, esperar = [], condicion.wait

    def contando(tiempo=None):
        despertares.append(tiempo)
        return esperar(tiempo)

    condicion.wait = contando
    b = Pide("b", limites=corto)
    b.join(2)
    assert b.turno is not None and len(despertares) <= 2, despertares
    assert all(tiempo is not None and tiempo > 0 for tiempo in despertares)


def test_el_turno_vence_justo_cuando_su_dueno_anexa_y_entra_uno_solo(monkeypatch):
    ahora = [0.0]
    monkeypatch.setattr(turnos, "reloj", lambda: ahora[0])
    diez = turnos.Limites(plazo=10, espera=1000, maximo=6, por_equipo=2)
    a, b = formar("ab", limites=diez)
    a.join(1)
    cabeza = [1]

    def anexar_sobre(base):
        def anexar(permitido):
            if base != cabeza[0]:
                return {"estado": "base_vieja", "seq": cabeza[0]}
            if not permitido:
                return {"estado": "en_turno", "seq": cabeza[0]}
            cabeza[0] += 1
            return {"estado": "aceptada", "seq": cabeza[0]}

        return anexar

    ahora[0] = 10.0
    assert turnos.anexando("n", a.turno.token, anexar_sobre(1))["estado"] == "en_turno"
    with turnos._de("n").condicion:
        turnos._de("n").condicion.notify_all()
    b.join(1)
    assert b.turno is not None and b.turno.vence == 20.0
    assert turnos.anexando("n", b.turno.token, anexar_sobre(1))["estado"] == "aceptada"
    assert (
        turnos.anexando("n", a.turno.token, anexar_sobre(1))["estado"] == "base_vieja"
    )
    assert cabeza[0] == 2


def nueva_fila():
    cuenta = itertools.count(1)
    return Fila(lambda: f"t{next(cuenta)}")


def pet(instalacion, ficha="1"):
    return Peticion(instalacion, ficha)


def pedir_a_la_fila(fila, peticion, ahora=0, tope=2):
    return fila.pedir(peticion, ahora, tope, PLAZO_FILA)


def test_fila_sin_nadie_cualquiera_anexa_y_con_turno_solo_su_token():
    fila = nueva_fila()
    assert fila.juicio(None, 0) == LIBRE
    pedir_a_la_fila(fila, pet("a"))
    token = fila.turno.token
    assert [fila.juicio(t, 1) for t in (None, "inventado", token)] == [
        AJENO,
        AJENO,
        PROPIO,
    ]


def test_fila_el_traspaso_es_en_el_mismo_paso():
    fila = nueva_fila()
    for nombre in "abc":
        pedir_a_la_fila(fila, pet(nombre))
    orden = []
    for _ in range(3):
        orden.append(fila.turno.peticion.instalacion)
        fila.consumir(1)
        assert fila.turno is None or fila.juicio(None, 1) == AJENO
    assert orden == list("abc") and fila.turno is None


def test_fila_el_turno_vence_y_un_token_vencido_es_como_ninguno():
    fila = nueva_fila()
    pedir_a_la_fila(fila, pet("a"))
    viejo = fila.turno.token
    pedir_a_la_fila(fila, pet("b"), 1)
    assert fila.juicio(viejo, PLAZO_FILA - 0.001) == PROPIO
    assert fila.juicio(viejo, PLAZO_FILA) == AJENO
    assert fila.turno.peticion == pet("b") and fila.turno.vence == 2 * PLAZO_FILA
    fila.consumir(2 * PLAZO_FILA)
    assert fila.juicio(viejo, 2 * PLAZO_FILA) == LIBRE


def test_fila_misma_ficha_conserva_lugar_y_cupo_por_computadora():
    fila = nueva_fila()
    pedir_a_la_fila(fila, pet("a"))
    primera = pedir_a_la_fila(fila, pet("b"))
    pedir_a_la_fila(fila, pet("c"))
    segunda = pedir_a_la_fila(fila, pet("b"), 1)
    assert fila.espera == [pet("b"), pet("c")]
    assert not fila.vigente(pet("b"), primera) and fila.vigente(pet("b"), segunda)
    assert (
        pedir_a_la_fila(fila, pet("b", "2"))
        and pedir_a_la_fila(fila, pet("b", "3")) is None
    )


def test_fila_quien_tiene_el_turno_y_vuelve_a_pedir_recibe_el_mismo():
    fila = nueva_fila()
    pedir_a_la_fila(fila, pet("a"))
    token = fila.turno.token
    pedir_a_la_fila(fila, pet("a"), 3)
    assert fila.turno_de(pet("a"), 3).token == token and fila.turno.vence == PLAZO_FILA


@pytest.mark.parametrize("quitada", ["a", "b"])
def test_fila_quitar_no_bloquea(quitada):
    fila = nueva_fila()
    for nombre in "abc":
        pedir_a_la_fila(fila, pet(nombre))
    fila.quitar(quitada, 1)
    restantes = [fila.turno.peticion.instalacion] + [p.instalacion for p in fila.espera]
    assert restantes == [n for n in "abc" if n != quitada]


def test_fila_espera_maxima_es_los_de_delante_por_el_plazo():
    fila = nueva_fila()
    for nombre in "abcdef":
        pedir_a_la_fila(fila, pet(nombre))
    for k, nombre in enumerate("abcdef"):
        assert k == 0 or fila.turno_de(pet(nombre), k * PLAZO_FILA - 0.001) is None
        assert fila.turno_de(pet(nombre), k * PLAZO_FILA) is not None


def test_turnos_maximo_acepta_tres_y_los_minimos_son_dos_segundos(transactional_db):
    from emision import ajustes

    for clave, valor in (("turnos_maximo", 3), ("turno_plazo", 2), ("turno_espera", 2)):
        Ajuste.objects.create(clave=clave, valor=valor)
        assert ajustes.valor(clave) == valor
    Ajuste.objects.filter(clave="turno_plazo").update(valor=1)
    assert ajustes.valor("turno_plazo") == 5
