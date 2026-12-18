"""Ataques de Central al turno justo (contrato-turno + DISENO-turno §0 y §4): 1, 2 (con 9 y 11), 3 (con 13 y 14), 4 y 7.

Central real (Django) servida por waitress en hilos; plazos cortos por `Ajuste`.
"""
import base64
import http.client
import json
import secrets
import threading
import time
from datetime import timedelta

import pytest
import waitress
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.core.wsgi import get_wsgi_application
from django.test import Client

from emision import reloj
from emision import servicios as emision
from emision.models import Ajuste, Rechazo
from nucleo import licencia
from replica import avisos, formato
from replica.models import Entrada

RUTA = "/v1/enlace/"
RAPIDO = 1.5
TUYO = {"estado", "turno", "cabeza", "plazo"}


def _post_local(ruta, cuerpo):
    return Client().post(ruta, json.dumps(cuerpo), content_type="application/json")


class Equipo:
    def __init__(self, negocio):
        self.privada = Ed25519PrivateKey.generate()
        publica = self.privada.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.huella = licencia.huella(publica)
        self._candado = threading.Lock()
        self.sellos = 0
        carga = {
            "formato": 1,
            "producto": "ariasmos",
            "tipo": "activacion",
            "instalacion": self.huella,
            "momento": licencia.texto_de(reloj.ahora()),
            "sello": "f" * 32,
            "version": "1.0.0",
        }
        cuerpo = {
            "codigo": emision.crear_codigo(negocio),
            "llave_publica": base64.b64encode(publica).decode(),
            **licencia.firmar(carga, self.privada),
        }
        assert _post_local("/v1/activar", cuerpo).status_code == 200

    def cuerpo(self, accion, datos, adjunto=None):
        with self._candado:
            self.sellos += 1
            sello = f"{self.sellos:032x}"
        carga = {
            "formato": 1,
            "producto": "ariasmos",
            "tipo": "servicio",
            "instalacion": self.huella,
            "momento": licencia.texto_de(reloj.ahora()),
            "sello": sello,
            "version": "1.0.0",
            "accion": accion,
            "datos": datos,
        }
        cuerpo = {"instalacion": self.huella, **licencia.firmar(carga, self.privada)}
        if adjunto is not None:
            cuerpo["adjunto"] = base64.b64encode(adjunto).decode()
        return json.dumps(cuerpo)

    def local(self, nombre, datos=None, adjunto=None):
        return Client().post(
            f"{RUTA}{nombre}",
            self.cuerpo(f"enlace_{nombre}", datos or {}, adjunto),
            content_type="application/json",
        )


class Cadena:
    def __init__(self, negocio):
        self.negocio = negocio
        self.seq = 0
        self.previo = formato.PREVIO_INICIAL

    def entrada(self, tipo=formato.DATOS, seq=None, previo=None, marca="x"):
        cuerpo = marca.encode().ljust(16, b"\0")
        encabezado = formato.ENCABEZADO.pack(
            formato.MAGIA_ENTRADA, 1, tipo, self.negocio.pk.bytes, 0,
            seq or self.seq + 1, previo or self.previo,
            bytes(16), bytes(8), bytes(32), 0, len(cuerpo),
        )
        return encabezado + cuerpo + bytes(formato.LARGO_FIRMA)

    def avanzar(self, entrada):
        self.seq += 1
        self.previo = formato.huella(entrada)


def _foto(negocio):
    encabezado = formato.ENCABEZADO_FOTO.pack(
        formato.MAGIA_FOTO, 1, negocio.pk.bytes, 0, 1, bytes(32), bytes(16), bytes(32), 16
    )
    return encabezado + bytes(16 + formato.LARGO_FIRMA)


class Respuesta:
    def __init__(self, estado, cuerpo, segundos):
        self.estado, self.cuerpo, self.segundos = estado, cuerpo, segundos

    def __repr__(self):
        return f"<{self.estado} {self.cuerpo} {self.segundos:.2f}s>"


class Servidor:
    def __init__(self):
        self.servidor = waitress.create_server(
            get_wsgi_application(), host="127.0.0.1", port=0, threads=8
        )
        threading.Thread(target=self.servidor.run, daemon=True).start()
        self.dados = []

    def post(self, equipo, nombre, datos=None, adjunto=None):
        cuerpo = equipo.cuerpo(f"enlace_{nombre}", datos or {}, adjunto)
        conexion = http.client.HTTPConnection(
            "127.0.0.1", self.servidor.effective_port, timeout=40
        )
        inicio = time.monotonic()
        conexion.request(
            "POST", f"{RUTA}{nombre}", cuerpo,
            {"Content-Type": "application/json", "Host": "testserver"},
        )
        crudo = conexion.getresponse()
        texto = crudo.read()
        segundos = time.monotonic() - inicio
        conexion.close()
        try:
            datos_respuesta = {k: v for k, v in json.loads(texto).items() if k != "acuse"}
        except ValueError:
            datos_respuesta = {"crudo": texto[:200]}
        if datos_respuesta.get("estado") == "tuyo":
            self.dados.append((equipo, datos_respuesta.get("turno")))
        return Respuesta(crudo.status, datos_respuesta, segundos)

    def abrir_avisos(self, equipo):
        conexion = http.client.HTTPConnection(
            "127.0.0.1", self.servidor.effective_port, timeout=10
        )
        conexion.request(
            "POST", f"{RUTA}avisos", equipo.cuerpo("enlace_avisos", {}),
            {"Content-Type": "application/json", "Host": "testserver"},
        )
        estado_http = conexion.getresponse().status
        conexion.close()
        return estado_http

    def turno(self, equipo, ficha=None):
        return self.post(equipo, "turno", {"ficha": ficha or secrets.token_hex(16)})

    def soltar(self, equipo, token):
        return self.post(equipo, "turno_soltar", {"turno": token})

    def anexar(self, equipo, entrada, token=None):
        return self.post(equipo, "anexar", {"turno": token} if token else {}, entrada)


class EnHilo(threading.Thread):
    def __init__(self, funcion, *argumentos):
        super().__init__(daemon=True)
        self.funcion, self.argumentos, self.resultado = funcion, argumentos, None
        self.start()

    def run(self):
        self.resultado = self.funcion(*self.argumentos)

    def fin(self, limite=30):
        self.join(limite)
        assert not self.is_alive(), "la petición de turno nunca terminó"
        return self.resultado


class Colandose:
    """Varios hilos que anexan sin turno, sin parar, una entrada válida para el comparar y cambiar."""

    def __init__(self, servidor, equipo, entrada, hilos=4):
        self.alto = threading.Event()
        self.respuestas = []
        self.hilos = [
            threading.Thread(target=self._golpear, args=(servidor, equipo, entrada), daemon=True)
            for _ in range(hilos)
        ]

    def _golpear(self, servidor, equipo, entrada):
        while not self.alto.is_set():
            respuesta = servidor.anexar(equipo, entrada)
            self.respuestas.append(respuesta.cuerpo.get("estado", respuesta.estado))

    def __enter__(self):
        [hilo.start() for hilo in self.hilos]
        return self

    def __exit__(self, *_):
        self.alto.set()
        [hilo.join(15) for hilo in self.hilos]


def tuyo(respuesta, cabeza=None):
    assert respuesta.estado == 200 and respuesta.cuerpo.get("estado") == "tuyo", (
        f"se esperaba 200 {{estado: tuyo}} de /v1/enlace/turno y llegó {respuesta!r}"
    )
    assert set(respuesta.cuerpo) == TUYO, respuesta
    assert len(respuesta.cuerpo["turno"]) == 32 and int(respuesta.cuerpo["turno"], 16) >= 0
    if cabeza is not None:
        assert respuesta.cuerpo["cabeza"] == cabeza, respuesta
    return respuesta.cuerpo["turno"]


def estado(respuesta):
    assert respuesta.estado == 200, respuesta
    return respuesta.cuerpo["estado"]


def ajustar(**valores):
    for clave, valor in valores.items():
        Ajuste.objects.update_or_create(clave=clave, defaults={"valor": valor})


def negocio_con_enlace(nombre, cuantos):
    negocio = emision.crear_negocio(nombre, instalaciones=8, equipos=3)
    emision.registrar_pago(negocio, reloj.ahora().date() + timedelta(days=90))
    cadena = Cadena(negocio)
    principal = Equipo(negocio)
    genesis = cadena.entrada(formato.GENESIS)
    adjunto = len(genesis).to_bytes(4, "big") + genesis + _foto(negocio)
    assert principal.local("crear", adjunto=adjunto).status_code == 200
    cadena.avanzar(genesis)
    equipos = [principal] + [admitir(principal, Equipo(negocio)) for _ in range(cuantos - 1)]
    return negocio, cadena, equipos


def admitir(principal, nueva):
    codigo = secrets.token_hex(16)
    assert principal.local("buzon_abrir", {"buzon": codigo}).status_code == 200
    assert nueva.local("solicitar", {"buzon": codigo}, b"solicitud").status_code == 200
    assert principal.local("responder", {"buzon": codigo}, b"respuesta").status_code == 200
    return nueva


def en_fila(servidor, equipo):
    espera = EnHilo(servidor.turno, equipo)
    time.sleep(0.4)
    assert espera.is_alive(), f"debía quedarse esperando turno: {espera.resultado!r}"
    return espera


@pytest.fixture(scope="module")
def servidor():
    return Servidor()


@pytest.fixture
def central(servidor, transactional_db):
    servidor.dados.clear()
    yield servidor
    for equipo, token in servidor.dados:
        try:
            servidor.soltar(equipo, token)
        except OSError:
            pass
    for clave in list(avisos._conexiones):
        avisos.expulsar(*clave)


def test_1_no_admitida_ajena_o_revocada_no_pide_ni_suelta_turno(central):
    ajustar(rechazos_por_hora=10000, turno_plazo=10, turno_espera=13)
    negocio, cadena, (dueno, siguiente, revocada) = negocio_con_enlace("Negocio A", 3)
    no_admitida = Equipo(negocio)
    _, _, (ajena_con_enlace,) = negocio_con_enlace("Negocio B", 1)
    otro = emision.crear_negocio("Negocio C", instalaciones=2)
    emision.registrar_pago(otro, reloj.ahora().date() + timedelta(days=90))
    ajena_sin_enlace = Equipo(otro)
    emision.revocar(negocio, revocada.huella, False)

    token = tuyo(central.turno(dueno), cabeza=1)
    espera = en_fila(central, siguiente)
    for intruso in (no_admitida, ajena_sin_enlace, revocada):
        pedida = central.turno(intruso)
        assert pedida.estado == 403 and pedida.segundos < RAPIDO, pedida
        assert central.soltar(intruso, token).estado == 403
    ajena = central.soltar(ajena_con_enlace, token)
    assert (ajena.estado, ajena.cuerpo) == (200, {"ok": True})
    assert espera.is_alive(), "un intruso soltó el turno ajeno"
    assert estado(central.anexar(dueno, cadena.entrada())) == "en_turno"

    entrada = cadena.entrada()
    assert estado(central.anexar(dueno, entrada, token)) == "aceptada"
    cadena.avanzar(entrada)
    segundo = tuyo(espera.fin(), cabeza=2)
    assert central.soltar(siguiente, segundo).cuerpo == {"ok": True}
    otra_vez = central.turno(dueno)
    assert otra_vez.segundos < RAPIDO, "un intruso quedó formado en la fila"
    tuyo(otra_vez)


def test_2_sin_token_valido_no_se_anexa_ni_en_el_traspaso(central):
    ajustar(turno_plazo=4, turno_espera=13)
    negocio, cadena, equipos = negocio_con_enlace("Negocio A", 3)
    _, _, (otra,) = negocio_con_enlace("Negocio B", 1)
    primera = cadena.entrada()
    assert estado(central.anexar(equipos[0], primera)) == "aceptada"
    cadena.avanzar(primera)
    previo_de_primera = Entrada.objects.get(enlace__negocio=negocio, seq=1).huella

    vencido = tuyo(central.turno(equipos[0]))
    time.sleep(4.5)
    de_otro_enlace = tuyo(central.turno(otra))
    token = tuyo(central.turno(equipos[0]), cabeza=2)
    dueno, espera_de, intruso = equipos
    for ronda in range(6):
        espera = en_fila(central, espera_de)
        cabeza = cadena.seq
        if ronda == 0:
            for malo in (None, vencido, secrets.token_hex(16), de_otro_enlace):
                colada = central.anexar(intruso, cadena.entrada(marca="i"), malo)
                assert colada.cuerpo == {"estado": "en_turno", "seq": cabeza}, (malo, colada)
            assert central.anexar(intruso, primera).cuerpo == {"estado": "ya_estaba", "seq": 2}
            vieja = cadena.entrada(seq=2, previo=bytes(previo_de_primera), marca="v")
            assert central.anexar(intruso, vieja).cuerpo == {"estado": "base_vieja", "seq": cabeza}
        suya = cadena.entrada()
        cadena.avanzar(suya)
        detras = cadena.entrada(marca="i")
        with Colandose(central, intruso, detras) as golpe:
            assert estado(central.anexar(dueno, suya, token)) == "aceptada"
            despues = estado(central.anexar(intruso, detras))
            recibido = espera.fin()
        assert despues == "en_turno", f"ronda {ronda}: se coló sin turno en el traspaso"
        assert "aceptada" not in golpe.respuestas, f"ronda {ronda}: se coló sin turno"
        token = tuyo(recibido, cabeza=cabeza + 1)
        dueno, espera_de, intruso = espera_de, intruso, dueno
    final = cadena.entrada()
    assert estado(central.anexar(dueno, final, token)) == "aceptada"
    marcas = [bytes(c)[formato.ENCABEZADO.size:][:1] for c in Entrada.objects.filter(enlace__negocio=negocio).values_list("contenido", flat=True)]
    assert b"i" not in marcas and len(marcas) == 1 + 1 + 6 + 1


def test_3_pedir_sin_parar_no_cuela_ni_agota_hilos_ni_cuenta_como_rechazo(central):
    ajustar(turno_plazo=20, turno_espera=10, turnos_maximo=3, turnos_por_equipo=2)
    negocio, cadena, (dueno, primero, abusiva) = negocio_con_enlace("Negocio A", 3)
    _, _, (otro_dueno, otro_espera) = negocio_con_enlace("Negocio B", 2)
    token = tuyo(central.turno(dueno))
    espera_primero = en_fila(central, primero)
    abusivas = [en_fila(central, abusiva) for _ in range(2)]

    oleada = [EnHilo(central.turno, abusiva) for _ in range(12)]
    oleada = [hilo.fin() for hilo in oleada]
    oleada += [central.turno(abusiva) for _ in range(25)]
    for respuesta in oleada:
        assert (respuesta.estado, respuesta.cuerpo) == (200, {"estado": "ocupado"}), respuesta
        assert respuesta.segundos < RAPIDO, respuesta
    tuyo(central.turno(otro_dueno))
    lleno = central.turno(otro_espera)
    assert (lleno.estado, lleno.cuerpo) == (200, {"estado": "ocupado"}) and lleno.segundos < RAPIDO, lleno
    lectura = central.post(dueno, "entradas", {"desde": 1, "limite": 1})
    assert lectura.estado == 200 and lectura.segundos < RAPIDO, "los hilos de Central quedaron dormidos"
    assert Rechazo.objects.count() == 0
    assert central.abrir_avisos(abusiva) == 200, "«ocupado» se anotó como rechazo"

    assert all(hilo.is_alive() for hilo in [espera_primero, *abusivas])
    assert central.soltar(dueno, token).cuerpo == {"ok": True}
    token = tuyo(espera_primero.fin(), cabeza=1)
    assert all(hilo.is_alive() for hilo in abusivas), "la abusiva se coló delante"
    entrada = cadena.entrada()
    assert estado(central.anexar(primero, entrada, token)) == "aceptada"
    cadena.avanzar(entrada)
    for hilo in abusivas:
        token = tuyo(hilo.fin(), cabeza=cadena.seq)
        entrada = cadena.entrada()
        assert estado(central.anexar(abusiva, entrada, token)) == "aceptada"
        cadena.avanzar(entrada)


def test_4_dueno_que_nunca_anexa_pasa_al_siguiente_sin_que_nadie_se_cuele(central):
    ajustar(turno_plazo=2, turno_espera=13)
    negocio, cadena, equipos = negocio_con_enlace("Negocio A", 3)
    muerto, espera_de, intruso = equipos
    for ronda in range(5):
        abandonado = tuyo(central.turno(muerto), cabeza=cadena.seq)
        dado = time.monotonic()
        espera = en_fila(central, espera_de)
        detras = cadena.entrada(marca="i")
        with Colandose(central, intruso, detras) as golpe:
            recibido = espera.fin()
            tardo = time.monotonic() - dado
        assert "aceptada" not in golpe.respuestas, f"ronda {ronda}: se coló al vencer el turno"
        token = tuyo(recibido, cabeza=cadena.seq)
        assert 1.5 <= tardo <= 4.5, f"ronda {ronda}: el turno pasó a los {tardo:.2f}s con plazo 2s"
        tarde = central.anexar(muerto, cadena.entrada(marca="m"), abandonado)
        assert tarde.cuerpo == {"estado": "en_turno", "seq": cadena.seq}, tarde
        suya = cadena.entrada()
        assert estado(central.anexar(espera_de, suya, token)) == "aceptada"
        cadena.avanzar(suya)
        muerto, espera_de, intruso = espera_de, intruso, muerto


def test_7_equipo_dado_de_baja_con_turno_o_en_fila_no_bloquea(central):
    ajustar(turno_plazo=20, turno_espera=13)
    negocio, cadena, (principal, con_turno, esperando) = negocio_con_enlace("Negocio A", 3)
    viejo = tuyo(central.turno(con_turno))
    espera = en_fila(central, esperando)
    assert central.post(principal, "quitar", {"instalacion": con_turno.huella}).estado == 200
    token = tuyo(espera.fin(), cabeza=1)
    assert espera.resultado.segundos < 0.4 + RAPIDO, "la baja del dueño no pasó el turno"
    assert central.anexar(con_turno, cadena.entrada(), viejo).estado == 403

    tercera = admitir(principal, Equipo(negocio))
    quitada = en_fila(central, tercera)
    despues = en_fila(central, principal)
    assert central.post(principal, "quitar", {"instalacion": tercera.huella}).estado == 200
    fuera = quitada.fin(RAPIDO + 1)
    assert fuera.estado == 403, fuera
    assert despues.is_alive()
    assert central.soltar(esperando, token).cuerpo == {"ok": True}
    inicio = time.monotonic()
    token = tuyo(despues.fin(), cabeza=1)
    assert time.monotonic() - inicio < RAPIDO, "la computadora quitada seguía en la fila"
    entrada = cadena.entrada()
    assert estado(central.anexar(principal, entrada, token)) == "aceptada"
    assert central.turno(tercera).estado == 403
