import base64
import http.client
import json
import threading
from datetime import timedelta
from io import StringIO

import pytest
import waitress
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.wsgi import get_wsgi_application
from django.db import connection
from django.test import Client
from test_mensajeria import Equipo as EquipoBase

from emision import reloj
from emision import servicios as emision
from emision.models import Ajuste, Bitacora, Rechazo
from nucleo import licencia
from replica import avisos, formato
from replica.models import Admitido, Archivo, Buzon, Enlace, Entrada, Foto

RUTA = "/v1/enlace/"
MEGA = 1024 * 1024


class Equipo(EquipoBase):
    def cuerpo(self, accion, datos, adjunto=None):
        self.sellos += 1
        carga = {
            "formato": 1,
            "producto": "ariasmos",
            "tipo": "servicio",
            "instalacion": self.huella,
            "momento": licencia.texto_de(reloj.ahora()),
            "sello": f"{self.sellos:032x}",
            "version": "1.0.0",
            "accion": accion,
            "datos": datos,
        }
        cuerpo = {"instalacion": self.huella, **licencia.firmar(carga, self.privada)}
        if adjunto is not None:
            cuerpo["adjunto"] = base64.b64encode(adjunto).decode()
        return json.dumps(cuerpo)

    def pedir(self, ruta, accion, datos, adjunto=None, **_):
        return Client().post(
            ruta, self.cuerpo(accion, datos, adjunto), content_type="application/json"
        )

    def enlace(self, nombre, datos=None, adjunto=None):
        return self.pedir(f"{RUTA}{nombre}", f"enlace_{nombre}", datos or {}, adjunto)


class Cadena:
    def __init__(self, negocio):
        self.negocio = negocio
        self.seq = 0
        self.previo = formato.PREVIO_INICIAL

    def entrada(self, tipo=formato.DATOS, seq=None, previo=None, marca="x"):
        cuerpo = marca.encode().ljust(16, b"\0")
        encabezado = formato.ENCABEZADO.pack(
            formato.MAGIA_ENTRADA,
            1,
            tipo,
            self.negocio.pk.bytes,
            0,
            seq or self.seq + 1,
            previo or self.previo,
            bytes(16),
            bytes(8),
            bytes(32),
            0,
            len(cuerpo),
        )
        return encabezado + cuerpo + bytes(formato.LARGO_FIRMA)

    def avanzar(self, entrada):
        self.seq += 1
        self.previo = formato.huella(entrada)


def foto(negocio, seq=1):
    encabezado = formato.ENCABEZADO_FOTO.pack(
        formato.MAGIA_FOTO,
        1,
        negocio.pk.bytes,
        0,
        seq,
        bytes(32),
        bytes(16),
        bytes(32),
        16,
    )
    return encabezado + bytes(16 + formato.LARGO_FIRMA)


def creacion(genesis, una_foto):
    return len(genesis).to_bytes(4, "big") + genesis + una_foto


def cuerpo_de(respuesta):
    return {k: v for k, v in respuesta.json().items() if k != "acuse"}


def decodificar(texto):
    return base64.b64decode(texto)


@pytest.fixture(autouse=True)
def sin_avisos_pendientes():
    # Los canales viven en memoria y se guardan por número de enlace. La base de
    # pruebas reutiliza números tras deshacer una prueba; sin limpiar, el aviso
    # rezagado de otra prueba le llega a un enlace nuevo con el mismo número.
    avisos._canales.clear()
    yield
    for clave in list(avisos._conexiones):
        avisos.expulsar(*clave)
    avisos._canales.clear()


@pytest.fixture
def negocio(db):
    negocio = emision.crear_negocio("Negocio de prueba", instalaciones=4, equipos=3)
    emision.registrar_pago(negocio, reloj.ahora().date() + timedelta(days=90))
    return negocio


def negocio_pagado(nombre):
    otro = emision.crear_negocio(nombre)
    emision.registrar_pago(otro, reloj.ahora().date() + timedelta(days=90))
    return otro


@pytest.fixture
def cadena(negocio):
    return Cadena(negocio)


@pytest.fixture
def principal(negocio, cadena):
    equipo = Equipo(negocio)
    genesis = cadena.entrada(formato.GENESIS)
    respuesta = equipo.enlace("crear", adjunto=creacion(genesis, foto(negocio)))
    assert respuesta.status_code == 200
    cadena.avanzar(genesis)
    return equipo


def anexar(equipo, cadena, **extra):
    entrada = cadena.entrada(**extra)
    respuesta = equipo.enlace("anexar", adjunto=entrada)
    if respuesta.status_code == 200 and respuesta.json()["estado"] == "aceptada":
        cadena.avanzar(entrada)
    return respuesta


def admitir(principal, nueva, codigo="a" * 32):
    assert principal.enlace("buzon_abrir", {"buzon": codigo}).status_code == 200
    assert nueva.enlace("solicitar", {"buzon": codigo}, b"solicitud").status_code == 200
    assert (
        principal.enlace("responder", {"buzon": codigo}, b"respuesta").status_code
        == 200
    )


def causa_del_ultimo_rechazo():
    return Bitacora.objects.filter(accion="rechazo").latest("id").datos["causa"]


def test_crear_guarda_la_cabeza_y_solo_una_vez(negocio, cadena, principal):
    enlace = Enlace.objects.get(negocio=negocio)
    assert (enlace.cabeza_seq, bytes(enlace.cabeza_huella)) == (1, cadena.previo)
    assert Admitido.objects.filter(enlace=enlace).count() == 1
    otra = Equipo(negocio)
    respuesta = otra.enlace(
        "crear",
        adjunto=creacion(Cadena(negocio).entrada(formato.GENESIS), foto(negocio)),
    )
    assert (respuesta.status_code, causa_del_ultimo_rechazo()) == (409, "ya_existe")


@pytest.mark.parametrize(
    "fallo",
    ["tipo", "seq", "previo", "negocio", "foto_ajena", "foto_seq", "corta", "vacio"],
)
def test_crear_rechaza_lo_que_no_es_un_comienzo_valido(negocio, cadena, fallo):
    genesis = cadena.entrada(formato.GENESIS)
    adjunto = {
        "tipo": creacion(cadena.entrada(formato.DATOS), foto(negocio)),
        "seq": creacion(cadena.entrada(formato.GENESIS, seq=2), foto(negocio)),
        "previo": creacion(
            cadena.entrada(formato.GENESIS, previo=b"\1" * 32), foto(negocio)
        ),
        "negocio": creacion(
            Cadena(emision.crear_negocio("Otro")).entrada(formato.GENESIS),
            foto(negocio),
        ),
        "foto_ajena": creacion(genesis, b"XXXX" + foto(negocio)[4:]),
        "foto_seq": creacion(genesis, foto(negocio, seq=2)),
        "corta": b"\0\0",
        "vacio": b"",
    }[fallo]
    respuesta = Equipo(negocio).enlace("crear", adjunto=adjunto)
    assert respuesta.status_code == 400
    assert not Enlace.objects.exists()


def test_anexar_acepta_repite_y_marca_base_vieja(negocio, cadena, principal):
    primera = cadena.entrada()
    assert cuerpo_de(principal.enlace("anexar", adjunto=primera)) == {
        "estado": "aceptada",
        "seq": 2,
    }
    cadena.avanzar(primera)
    assert cuerpo_de(principal.enlace("anexar", adjunto=primera)) == {
        "estado": "ya_estaba",
        "seq": 2,
    }
    distinta = cadena.entrada(
        seq=2, previo=Entrada.objects.get(seq=1).huella, marca="y"
    )
    assert cuerpo_de(principal.enlace("anexar", adjunto=distinta)) == {
        "estado": "base_vieja",
        "seq": 2,
    }
    salto = cadena.entrada(seq=4)
    assert principal.enlace("anexar", adjunto=salto).json()["estado"] == "base_vieja"
    desviada = cadena.entrada(previo=b"\2" * 32)
    assert cuerpo_de(principal.enlace("anexar", adjunto=desviada)) == {
        "estado": "base_vieja",
        "seq": 2,
    }
    enlace = Enlace.objects.get(negocio=negocio)
    assert enlace.cabeza_seq == 2
    assert enlace.total_bytes == sum(
        len(bytes(e.contenido)) for e in Entrada.objects.all()
    )


def test_anexar_rechaza_lo_que_no_es_una_entrada_de_este_negocio(
    negocio, cadena, principal
):
    otra = Cadena(emision.crear_negocio("Otro")).entrada()
    mala = [
        b"basura" * 100,
        cadena.entrada(formato.GENESIS, seq=2),
        otra,
        cadena.entrada()[:-1],
    ]
    assert [principal.enlace("anexar", adjunto=m).status_code for m in mala] == [
        400
    ] * 4
    assert principal.enlace("anexar").status_code == 400
    assert Entrada.objects.count() == 1


def test_entradas_pagina_y_corta_antes_de_cuatro_megas(negocio, cadena, principal):
    for numero in range(5):
        assert anexar(principal, cadena, marca=f"m{numero}").status_code == 200
    pedido = principal.enlace("entradas", {"desde": 3, "limite": 2}).json()
    assert pedido["cabeza"] == 6
    assert [
        formato.leer_encabezado(decodificar(e)).seq for e in pedido["entradas"]
    ] == [3, 4]
    assert principal.enlace("entradas", {"desde": 0, "limite": 2}).status_code == 400
    assert principal.enlace("entradas", {"desde": 1, "limite": 501}).status_code == 400
    assert principal.enlace("entradas", {"desde": 1}).status_code == 400
    enlace = Enlace.objects.get()
    gorda = bytes(3 * MEGA)
    for seq in (7, 8):
        Entrada.objects.create(
            enlace=enlace, seq=seq, huella=bytes(32), contenido=gorda
        )
    Enlace.objects.update(cabeza_seq=8)
    pedido = principal.enlace("entradas", {"desde": 7, "limite": 500}).json()
    assert len(pedido["entradas"]) == 1


def test_rutas_cerradas_a_quien_no_esta_admitido(negocio, cadena, principal):
    Ajuste.objects.create(clave="rechazos_por_hora", valor=1000)
    ajena = Equipo(negocio_pagado("Otro negocio"))
    mismo_negocio = Equipo(negocio)
    revocada = Equipo(negocio)
    emision.revocar(negocio, revocada.huella, False)
    rutas = {
        "anexar": ({}, cadena.entrada()),
        "entradas": ({"desde": 1, "limite": 1}, None),
        "foto_subir": ({"seq": 1}, foto(negocio)),
        "foto": ({"hasta": 1}, None),
        "archivo_subir": ({"id": "a" * 64}, b"x"),
        "archivo": ({"id": "a" * 64}, None),
        "buzon_abrir": ({"buzon": "a" * 32}, None),
        "buzon_leer": ({"buzon": "a" * 32}, None),
        "responder": ({"buzon": "a" * 32}, b"x"),
        "buzon_cerrar": ({"buzon": "a" * 32}, None),
        "quitar": ({"instalacion": principal.huella}, None),
    }
    for equipo in (ajena, mismo_negocio, revocada):
        for nombre, (datos, adjunto) in rutas.items():
            respuesta = equipo.enlace(nombre, datos, adjunto)
            assert respuesta.status_code == 403, nombre
    assert Entrada.objects.count() == 1
    assert Buzon.objects.count() == 0 and Foto.objects.count() == 1


def test_sin_pago_las_rutas_se_cierran_aunque_este_admitido(negocio, principal):
    negocio.pagado_hasta = reloj.ahora().date() - timedelta(days=1)
    negocio.save()
    assert principal.enlace("foto", {"hasta": 1}).status_code == 403


def test_un_rechazo_deja_su_causa_y_cuenta_para_el_limite(negocio, principal):
    mismo = Equipo(negocio)
    assert mismo.enlace("foto", {"hasta": 1}).status_code == 403
    assert causa_del_ultimo_rechazo() == "no_admitida"
    assert Rechazo.objects.count() == 1


def test_dos_peticiones_a_la_vez_solo_una_gana(
    negocio, cadena, principal, transactional_db
):
    nuevas = [cadena.entrada(marca="a"), cadena.entrada(marca="b")]
    pedidos = [principal.cuerpo("enlace_anexar", {}, e) for e in nuevas]
    estados = []

    def enviar(cuerpo):
        try:
            respuesta = Client().post(
                RUTA + "anexar", cuerpo, content_type="application/json"
            )
            estados.append(respuesta.json()["estado"])
        finally:
            connection.close()

    hilos = [threading.Thread(target=enviar, args=(p,)) for p in pedidos]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(estados) == ["aceptada", "base_vieja"]
    assert Enlace.objects.get().cabeza_seq == 2


def test_fotos_solo_hasta_la_cabeza_y_se_guardan_dos(negocio, cadena, principal):
    assert (
        principal.enlace("foto_subir", {"seq": 2}, foto(negocio, 2)).status_code == 409
    )
    assert (
        principal.enlace("foto_subir", {"seq": 0}, foto(negocio, 0)).status_code == 409
    )
    assert principal.enlace("foto_subir", {"seq": 1}, b"no es foto").status_code == 400
    for _ in range(3):
        anexar(principal, cadena)
        seq = cadena.seq
        assert cuerpo_de(
            principal.enlace("foto_subir", {"seq": seq}, foto(negocio, seq))
        ) == {"ok": True}
    assert sorted(Foto.objects.values_list("seq", flat=True)) == [3, 4]
    ultima = principal.enlace("foto", {"hasta": 3}).json()
    assert ultima["seq"] == 3 and decodificar(ultima["foto"]) == foto(negocio, 3)
    assert cuerpo_de(principal.enlace("foto", {"hasta": 2})) == {
        "seq": None,
        "foto": None,
    }


def test_archivos_por_identificador_y_sin_pisar(negocio, principal):
    identificador = "ab" * 32
    assert cuerpo_de(principal.enlace("archivo", {"id": identificador})) == {
        "archivo": None
    }
    principal.enlace("archivo_subir", {"id": identificador}, b"primero")
    assert cuerpo_de(
        principal.enlace("archivo_subir", {"id": identificador}, b"segundo")
    ) == {"ok": True}
    assert (
        decodificar(
            principal.enlace("archivo", {"id": identificador}).json()["archivo"]
        )
        == b"primero"
    )
    assert Archivo.objects.count() == 1
    assert principal.enlace("archivo_subir", {"id": "XYZ"}, b"x").status_code == 400
    assert (
        principal.enlace(
            "archivo_subir", {"id": identificador}, bytes(6 * MEGA + 1)
        ).status_code
        == 413
    )


def test_union_completa_por_buzon(negocio, cadena, principal):
    nueva = Equipo(negocio)
    codigo = "c" * 32
    vence = principal.enlace("buzon_abrir", {"buzon": codigo}).json()["vence"]
    assert licencia.momento_de(vence) > reloj.ahora()
    assert principal.enlace("buzon_abrir", {"buzon": codigo}).status_code == 409
    assert nueva.enlace("respuesta", {"buzon": codigo}).status_code == 404
    assert cuerpo_de(principal.enlace("buzon_leer", {"buzon": codigo})) == {
        "solicitud": None,
        "instalacion": None,
    }
    assert nueva.enlace("solicitar", {"buzon": codigo}, b"s" * 300).status_code == 200
    assert nueva.enlace("solicitar", {"buzon": codigo}, b"s").status_code == 409
    leida = principal.enlace("buzon_leer", {"buzon": codigo}).json()
    assert decodificar(leida["solicitud"]) == b"s" * 300
    assert leida["instalacion"] == nueva.huella
    assert cuerpo_de(nueva.enlace("respuesta", {"buzon": codigo})) == {
        "respuesta": None
    }
    assert principal.enlace("responder", {"buzon": codigo}, b"r").status_code == 200
    assert principal.enlace("responder", {"buzon": codigo}, b"r").status_code == 409
    assert (
        decodificar(nueva.enlace("respuesta", {"buzon": codigo}).json()["respuesta"])
        == b"r"
    )
    assert anexar(nueva, cadena).json()["estado"] == "aceptada"
    assert cuerpo_de(principal.enlace("buzon_cerrar", {"buzon": codigo})) == {
        "ok": True
    }
    assert Buzon.objects.count() == 0


def test_solicitud_a_buzon_ajeno_vencido_o_demasiado_larga_se_rechaza(
    negocio, principal
):
    codigo = "d" * 32
    principal.enlace("buzon_abrir", {"buzon": codigo})
    ajena = Equipo(negocio_pagado("Otro negocio"))
    assert ajena.enlace("solicitar", {"buzon": codigo}, b"s").status_code == 404
    nueva = Equipo(negocio)
    assert nueva.enlace("solicitar", {"buzon": codigo}, b"s" * 301).status_code == 413
    Buzon.objects.update(vence=reloj.ahora() - timedelta(seconds=1))
    assert nueva.enlace("solicitar", {"buzon": codigo}, b"s").status_code == 404
    assert Buzon.objects.count() == 0
    assert principal.enlace("buzon_leer", {"buzon": codigo}).status_code == 404


def test_abrir_otro_buzon_borra_el_anterior_y_responder_exige_lugar(negocio, principal):
    principal.enlace("buzon_abrir", {"buzon": "1" * 32})
    principal.enlace("buzon_abrir", {"buzon": "2" * 32})
    assert list(Buzon.objects.values_list("buzon", flat=True)) == ["2" * 32]
    admitir(principal, Equipo(negocio), "3" * 32)
    admitir(principal, Equipo(negocio), "4" * 32)
    ultima = Equipo(negocio)
    principal.enlace("buzon_abrir", {"buzon": "5" * 32})
    assert ultima.enlace("solicitar", {"buzon": "5" * 32}, b"s").status_code == 403
    assert causa_del_ultimo_rechazo() == "sin_lugar"
    assert Admitido.objects.count() == 3


def test_quien_ya_esta_admitido_no_puede_solicitar(negocio, principal):
    principal.enlace("buzon_abrir", {"buzon": "6" * 32})
    assert principal.enlace("solicitar", {"buzon": "6" * 32}, b"s").status_code == 403
    assert causa_del_ultimo_rechazo() == "ya_admitida"


def test_quitar_y_lo_que_no_se_puede_quitar(negocio, cadena, principal):
    segunda = Equipo(negocio)
    admitir(principal, segunda)
    assert (
        principal.enlace("quitar", {"instalacion": principal.huella}).status_code == 409
    )
    assert principal.enlace("quitar", {"instalacion": "f" * 64}).status_code == 404
    assert principal.enlace("quitar", {"instalacion": "mal"}).status_code == 400
    assert cuerpo_de(principal.enlace("quitar", {"instalacion": segunda.huella})) == {
        "ok": True
    }
    assert segunda.enlace("foto", {"hasta": 1}).status_code == 403
    assert anexar(segunda, cadena).status_code == 403
    assert (
        segunda.enlace("quitar", {"instalacion": principal.huella}).status_code == 403
    )
    assert Entrada.objects.count() == 1
    otra = Equipo(negocio)
    admitir(principal, otra, "e" * 32)
    assert cuerpo_de(otra.enlace("quitar", {"instalacion": principal.huella})) == {
        "ok": True
    }
    assert otra.enlace("quitar", {"instalacion": otra.huella}).status_code == 409
    assert causa_del_ultimo_rechazo() == "es_la_misma"
    assert Admitido.objects.count() == 1


def test_la_ultima_computadora_no_se_puede_quitar(negocio, principal):
    assert (
        principal.enlace("quitar", {"instalacion": principal.huella}).status_code == 409
    )


def test_peek_enlace_solo_muestra_metadatos(negocio, cadena, principal):
    salida = StringIO()
    call_command("peek", negocio.nombre, "enlace", stdout=salida)
    texto = salida.getvalue()
    assert texto.startswith("Enlace: cabeza 1 (")
    assert "| 1 entradas |" in texto and "fotos: 1 (última en 1)" in texto
    assert f"computadoras admitidas 1 de 3: {principal.huella[:16]} desde " in texto
    todo = StringIO()
    call_command("peek", negocio.nombre, stdout=todo)
    assert todo.getvalue().rstrip().endswith(texto.rstrip())
    sin = emision.crear_negocio("Sin enlace")
    vacio = StringIO()
    call_command("peek", sin.nombre, "enlace", stdout=vacio)
    assert vacio.getvalue().strip() == "Enlace: sin enlace"
    completo = StringIO()
    call_command("peek", sin.nombre, stdout=completo)
    assert "Enlace:" not in completo.getvalue()


def test_enlace_borrar_pide_confirmar_y_deja_empezar_de_nuevo(
    negocio, cadena, principal
):
    salida = StringIO()
    with pytest.raises(CommandError):
        call_command("enlace_borrar", negocio.nombre, stdout=salida)
    assert "cabeza 1" in salida.getvalue() and Enlace.objects.exists()
    call_command("enlace_borrar", negocio.nombre, "--confirmar", stdout=StringIO())
    assert not Enlace.objects.exists() and not Admitido.objects.exists()
    assert not Entrada.objects.exists() and not Foto.objects.exists()
    assert Bitacora.objects.filter(accion="enlace_borrado", negocio=negocio).exists()
    with pytest.raises(CommandError):
        call_command("enlace_borrar", negocio.nombre, "--confirmar", stdout=StringIO())
    nueva = Cadena(negocio)
    genesis = nueva.entrada(formato.GENESIS)
    otra = Equipo(negocio)
    assert (
        otra.enlace("crear", adjunto=creacion(genesis, foto(negocio))).status_code
        == 200
    )


class Servidor:
    def __init__(self):
        self.servidor = waitress.create_server(
            get_wsgi_application(), host="127.0.0.1", port=0, threads=8
        )
        threading.Thread(target=self.servidor.run, daemon=True).start()

    def post(self, equipo, accion, ruta=None, datos=None, adjunto=None):
        conexion = http.client.HTTPConnection(
            "127.0.0.1", self.servidor.effective_port, timeout=10
        )
        conexion.request(
            "POST",
            ruta or f"{RUTA}{accion}",
            equipo.cuerpo(f"enlace_{accion}", datos or {}, adjunto),
            {"Content-Type": "application/json", "Host": "testserver"},
        )
        return conexion.getresponse()


@pytest.fixture(scope="module")
def servidor():
    return Servidor()


def renglones(respuesta):
    while True:
        linea = respuesta.readline()
        if not linea:
            return
        if linea.strip():
            yield linea.decode()


def siguiente_evento(respuesta):
    for linea in renglones(respuesta):
        if linea.startswith("data:"):
            return json.loads(linea[5:])["seq"]


def test_los_avisos_llegan_sin_preguntar(
    servidor, negocio, cadena, principal, transactional_db
):
    segunda = Equipo(negocio)
    admitir(principal, segunda)
    flujo = servidor.post(principal, "avisos")
    assert flujo.status == 200
    assert flujo.getheader("Content-Type") == "text/event-stream"
    assert flujo.getheader("Cache-Control") == "no-store"
    assert flujo.getheader("X-Accel-Buffering") == "no"
    assert siguiente_evento(flujo) == 1
    assert anexar(segunda, cadena).status_code == 200
    assert siguiente_evento(flujo) == 2
    flujo.close()


def test_sin_novedad_llega_la_linea_de_mantenimiento(
    servidor, negocio, principal, monkeypatch, transactional_db
):
    monkeypatch.setattr(avisos, "ESPERA_MANTENIMIENTO", 0.1)
    flujo = servidor.post(principal, "avisos")
    lineas = renglones(flujo)
    assert next(lineas).startswith("data:")
    assert next(lineas) == ": \n"
    flujo.close()


def test_una_conexion_nueva_reemplaza_a_la_anterior(
    servidor, negocio, principal, transactional_db
):
    vieja = servidor.post(principal, "avisos")
    assert siguiente_evento(vieja) == 1
    nueva = servidor.post(principal, "avisos")
    assert siguiente_evento(nueva) == 1
    assert siguiente_evento(vieja) is None
    nueva.close()


def test_al_llegar_al_tope_se_avisa_que_esta_ocupado(
    servidor, negocio, principal, transactional_db
):
    Ajuste.objects.create(clave="avisos_maximo", valor=1)
    segunda = Equipo(negocio)
    admitir(principal, segunda)
    primera = servidor.post(principal, "avisos")
    assert siguiente_evento(primera) == 1
    ocupada = servidor.post(segunda, "avisos")
    assert (ocupada.status, json.loads(ocupada.read())) == (503, {"error": "ocupado"})
    primera.close()


def test_los_avisos_se_cierran_a_quien_no_esta_admitido_o_es_quitado(
    servidor, negocio, principal, transactional_db
):
    extraña = Equipo(negocio)
    assert servidor.post(extraña, "avisos").status == 403
    admitir(principal, extraña)
    flujo = servidor.post(extraña, "avisos")
    assert siguiente_evento(flujo) == 1
    assert (
        principal.enlace("quitar", {"instalacion": extraña.huella}).status_code == 200
    )
    assert next(renglones(flujo)).strip() == 'data: {"fuera": true}'
    assert siguiente_evento(flujo) is None
    assert servidor.post(extraña, "avisos").status == 403
