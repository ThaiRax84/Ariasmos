import threading
from datetime import date, datetime

import pytest

from muestras import INICIO, NEGOCIO, PADRE, Guion, Servidor, html_captcha, html_descarga, html_estado, html_exceso, html_no_encontrado, pdf_cep, pdf_de, xml_cep
from transferencias import cep

CLAVE = "MBAN01002612010012345678"
DIA = date(2026, 12, 1)


def consultar(guion, criterio=cep.RASTREO, valor=CLAVE, monto=350000, **opciones):
    opciones.setdefault("limitador", cep.Limitador(100, 1))
    return cep.consultar(DIA, criterio, valor, "40012", "40014", NEGOCIO, monto, transporte=guion, **opciones)


def test_confirmado_por_clave_lee_xml_y_referencia_del_pdf():
    guion = Guion([INICIO, (200, html_descarga()), (200, xml_cep(concepto="COLEGIATURA 7654321")), (200, pdf_cep())])
    r = consultar(guion)
    assert r.estado == cep.CONFIRMADO and r.confirmado
    assert r.clave_rastreo == CLAVE and r.monto == 350000 and r.referencia == "1234567"
    assert r.concepto == "COLEGIATURA 7654321" and r.tipo_pago == 1
    assert r.ordenante.cuenta == PADRE and r.ordenante.banco == "BBVA MEXICO" and r.ordenante.nombre == "MARIA PEREZ LOPEZ"
    assert r.beneficiario.cuenta == NEGOCIO
    assert r.abono == datetime(2026, 12, 1, 10, 15, 22, tzinfo=cep.ZONA_BANXICO)
    assert r.fecha_operacion == DIA and r.emisor == "40012" and r.receptor == "40014"
    assert [p[:2] for p in guion.pedidos] == [("GET", ""), ("POST", "valida.do"), ("GET", "descarga.do?formato=XML"), ("GET", "descarga.do?formato=PDF")]


def test_formulario_como_la_pagina_de_banxico():
    guion = Guion([INICIO, (200, html_no_encontrado())])
    consultar(guion, monto=1388770)
    formulario = guion.pedidos[1][2]
    assert formulario == {
        "tipoCriterio": "T", "fecha": "01-12-2026", "criterio": CLAVE, "emisor": "40012", "receptor": "40014", "cuenta": NEGOCIO,
        "receptorParticipante": "0", "monto": "13887.70", "captcha": "c", "tipoConsulta": "1",
    }


def test_confirmado_por_referencia_no_baja_pdf():
    guion = Guion([INICIO, (200, html_descarga()), (200, xml_cep())])
    r = consultar(guion, criterio=cep.REFERENCIA, valor="1234567")
    assert r.estado == cep.CONFIRMADO and r.referencia == "1234567" and r.clave_rastreo == CLAVE
    assert guion.pedidos[1][2]["tipoCriterio"] == "R" and len(guion.pedidos) == 3


def test_si_el_pdf_falla_sigue_confirmado_sin_referencia():
    guion = Guion([INICIO, (200, html_descarga()), (200, xml_cep()), (500, b"")])
    r = consultar(guion)
    assert r.estado == cep.CONFIRMADO and r.referencia == ""


def test_referencia_del_pdf_en_la_misma_linea():
    contenido = pdf_de(["Referencia numérica 0012345", "Clave de rastreo", CLAVE])
    assert cep.referencia_de_pdf(contenido, CLAVE) == "0012345"
    assert cep.referencia_de_pdf(contenido, "OTRACLAVE123") == ""
    assert cep.referencia_de_pdf(b"no es pdf", CLAVE) == ""


@pytest.mark.parametrize(
    "estado, esperado",
    [("Liquidado", cep.PENDIENTE), ("En proceso", cep.PENDIENTE), ("Devuelto", cep.DEVUELTO), ("En proceso de devoluci&oacute;n", cep.DEVUELTO),
     ("Retornado", cep.DEVUELTO), ("Cancelado", cep.CANCELADO), ("Rechazado", cep.CANCELADO), ("No liquidado", cep.CANCELADO), ("No encontrado", cep.NO_ENCONTRADO)],
)
def test_estados_sin_cep(estado, esperado):
    r = consultar(Guion([INICIO, (200, html_estado(estado))]))
    assert r.estado == esperado and r.referencia == "1234567" and r.monto == 350000


def test_estado_desconocido_no_se_adivina():
    r = consultar(Guion([INICIO, (200, html_estado("Suspendido"))]))
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == "formato"


@pytest.mark.parametrize("cual", ["pago", "operacion"])
def test_no_encontrado_aunque_la_leyenda_nombre_estados(cual):
    r = consultar(Guion([INICIO, (200, html_no_encontrado(cual))]))
    assert r.estado == cep.NO_ENCONTRADO


def test_solo_estado_usa_tipo_consulta_cero():
    guion = Guion([INICIO, (200, html_estado("Devuelto", aviso=False))])
    r = consultar(guion, solo_estado=True)
    assert r.estado == cep.DEVUELTO and guion.pedidos[1][2]["tipoConsulta"] == "0"


def test_varios_pagos_por_referencia():
    r = consultar(Guion([INICIO, (200, html_estado(extra=1))]), criterio=cep.REFERENCIA, valor="1234567")
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == "varios_pagos"


@pytest.mark.parametrize(
    "respuestas, motivo",
    [
        ([INICIO, (200, html_captcha())], "captcha"),
        ([INICIO, (200, html_exceso())], "exceso_consultas"),
        ([INICIO, (200, html_descarga()), (200, html_exceso())], "exceso_consultas"),
        ([INICIO, (200, b"<script>meta:stats=ERR</script>")], "datos_rechazados"),
        ([INICIO, (500, b"")], "servidor"),
        ([INICIO, (404, b"")], "http"),
        ([cep.Falla("red")], "red"),
        ([INICIO, (200, b"x" * 3_000_000)], "respuesta_grande"),
        ([INICIO, (200, b"<html>otra cosa</html>")], "formato"),
        ([INICIO, (200, html_descarga()), (200, b"<html>error</html>")], "formato"),
    ],
)
def test_no_disponible(respuestas, motivo):
    r = consultar(Guion(respuestas))
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == motivo


def test_xml_con_entidades_se_rechaza_sin_leer():
    malo = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><SPEI_Tercero/>'
    r = consultar(Guion([INICIO, (200, html_descarga()), (200, malo)]))
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == "formato"


@pytest.mark.parametrize(
    "xml",
    [xml_cep(monto="3500.01"), xml_cep(cuenta="014180000000000001"), xml_cep(clave="OTRACLAVE0000000000")],
)
def test_xml_que_no_coincide_con_lo_consultado(xml):
    r = consultar(Guion([INICIO, (200, html_descarga()), (200, xml), (200, pdf_cep())]))
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == "no_coincide"


def test_tabla_de_otra_clave_no_coincide():
    r = consultar(Guion([INICIO, (200, html_estado(clave="OTRA123456789"))]))
    assert r.motivo == "no_coincide"


@pytest.mark.parametrize(
    "cambios, problema",
    [
        ({"criterio": "folio"}, "criterio"), ({"valor": "MBAN-0100"}, "clave_rastreo"), ({"valor": "A" * 31}, "clave_rastreo"),
        ({"criterio": cep.REFERENCIA, "valor": "12345678"}, "referencia"), ({"monto": 0}, "monto"), ({"monto": 35.5}, "monto"),
    ],
)
def test_datos_invalidos_no_consultan(cambios, problema):
    guion = Guion([])
    r = consultar(guion, **cambios)
    assert r.motivo == f"datos_invalidos:{problema}" and guion.sesiones == 0


def test_mismo_banco_no_consulta():
    guion = Guion([])
    r = cep.consultar(DIA, cep.RASTREO, CLAVE, "40014", "40014", NEGOCIO, 100, transporte=guion)
    assert r.motivo == "mismo_banco" and guion.sesiones == 0


def test_limitador_por_ventana_sin_esperar():
    reloj = [0.0]
    limitador = cep.Limitador(4, 15, reloj=lambda: reloj[0])
    guion = Guion([INICIO, (200, html_no_encontrado())] * 5)
    resultados = [consultar(guion, limitador=limitador).estado for _ in range(5)]
    assert resultados == [cep.NO_ENCONTRADO] * 4 + [cep.NO_DISPONIBLE]
    assert guion.sesiones == 4
    reloj[0] = 15.0
    assert consultar(guion, limitador=limitador).estado == cep.NO_ENCONTRADO


def test_limitador_entre_hilos():
    limitador = cep.Limitador(4, 60)
    tomados = []
    hilos = [threading.Thread(target=lambda: tomados.append(limitador.tomar())) for _ in range(20)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert tomados.count(True) == 4


def test_limitador_de_fabrica_es_compartido():
    assert cep.limitador_para(cep.AJUSTES) is cep.limitador_para(cep.Ajustes())
    assert cep.limitador_para(cep.Ajustes(maximo_consultas=2)).maximo == 2


def test_sesion_nueva_por_consulta():
    guion = Guion([INICIO, (200, html_no_encontrado())] * 2)
    consultar(guion)
    consultar(guion)
    assert guion.sesiones == 2


def test_como_aviso_y_datos():
    r = consultar(Guion([INICIO, (200, html_descarga()), (200, xml_cep()), (200, pdf_cep())]))
    aviso = r.como_aviso()
    assert aviso["folio"] == CLAVE and aviso["fecha"] == DIA and aviso["importe"] == 350000 and aviso["hora"] == "10:15:22"
    assert aviso["cuenta_pagador"] == PADRE and aviso["referencia"] == "1234567"
    assert r.datos()["abono"].startswith("2026-12-01T10:15:22")


def test_transporte_urllib_de_punta_a_punta(servidor):
    ajustes = cep.Ajustes(base_url=servidor, agente="Prueba/1.0 (honesto)")
    r = cep.consultar(DIA, cep.RASTREO, CLAVE, "40012", "40014", NEGOCIO, 350000, ajustes=ajustes, limitador=cep.Limitador(10, 1))
    assert r.estado == cep.CONFIRMADO and r.referencia == "1234567"
    assert all(v[2] == "Prueba/1.0 (honesto)" for v in Servidor.vistos if v[0] == "GET")
    assert Servidor.vistos[1][0] == "POST" and "tipoCriterio=T" in Servidor.vistos[1][2]
    assert Servidor.vistos[1][3] == "JSESSIONID=abc"


def test_transporte_urllib_corta_respuestas_grandes(servidor):
    ajustes = cep.Ajustes(base_url=servidor, max_bytes=1000)
    sesion = cep._Sesion(cep.transporte_urllib(ajustes), ajustes)
    with pytest.raises(cep.Falla) as error:
        sesion("GET", "otra")
    assert error.value.motivo == "respuesta_grande"


def test_transporte_urllib_sin_red():
    ajustes = cep.Ajustes(base_url="http://127.0.0.1:9/cep/", espera=1)
    r = cep.consultar(DIA, cep.RASTREO, CLAVE, "40012", "40014", NEGOCIO, 100, ajustes=ajustes, limitador=cep.Limitador(10, 1))
    assert r.estado == cep.NO_DISPONIBLE and r.motivo == "red"


def test_instituciones_del_dia(servidor):
    ajustes = cep.Ajustes(base_url=servidor)
    lista = cep.instituciones_del_dia(DIA, ajustes=ajustes, limitador=cep.Limitador(10, 1))
    assert lista == [("40012", "BBVA MEXICO"), ("40014", "SANTANDER"), ("90999", "NUEVA")]
    assert "fecha=01-12-2026" in Servidor.vistos[-1][1]
