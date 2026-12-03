import json

import pytest
from django.urls import reverse

from banco import conciliacion
from banco.models import MovimientoBancario, ReglaPagador
from cobros.models import Cargo, ConceptoCobro, Pago
from configuracion import plantillas
from rezagos import servicios as rezagos
from rezagos.models import LimiteAdeudo
from solicitudes import motor
from solicitudes.models import Solicitud
from transferencias import agenda, cep, presentacion, servicios
from transferencias.models import Comprobante

from .conftest import cliente
from .libro_ayudas import preparar_conceptos, titular_activo
from .test_fase_9b import _cargo_manual, activo, deuda, fijar, limite
from .test_transferencias import CLAVE, abono, datos, escuela  # noqa: F401


def test_con_certeza_media_no_se_aplica_dinero_y_queda_por_revisar(escuela):
    personas, ana, responder, consultas = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    ReglaPagador.objects.create(cuenta_pagador="012180011223344558", titular=beto, confirmaciones=3)
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    assert c.estado == "por_revisar" and c.titular is None
    assert not Pago.objects.filter(medio=Pago.BANCO).exists()
    assert c.movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and c.movimiento.sugerencia == ana.matricula


def test_cargo_sin_credito_aprobado_tras_apagar_el_credito_no_crea_el_cargo(personas):
    preparar_conceptos()
    ana = activo(personas, "Ana")
    deuda(ana, 40, 50000)
    limite("valor", 0)
    libros = ConceptoCobro.objects.get(nombre="Libros")
    _cargo_manual(personas["op"], ana, libros, 2)
    solicitud = Solicitud.objects.get(accion="cargo_sin_credito")
    fijar("se_da_credito", 0)
    with pytest.raises(motor.ErrorSolicitud, match="no da crédito"):
        motor.aprobar(solicitud, personas["sup"])
    assert not Cargo.objects.filter(titular=ana, concepto=libros).exists()


def test_un_error_al_comprobar_no_frena_a_los_demas_y_pasa_al_siguiente_intento(escuela, monkeypatch, caplog):
    personas, ana, responder, consultas = escuela
    otra = "MBAN01002612010087654321"
    responder(cep.Resultado(cep.PENDIENTE, clave_rastreo=CLAVE, monto=250000))
    primero = servicios.registrar("recepcion", datos(), personas["op"])
    segundo = servicios.registrar("recepcion", datos(clave=otra), personas["op"])

    llamadas = []

    def fallar_en_la_primera(**consulta):
        llamadas.append(consulta)
        if len(llamadas) == 1:
            raise RuntimeError("fallo de prueba")
        return cep.Resultado(cep.PENDIENTE, clave_rastreo=otra, monto=250000)

    monkeypatch.setattr(cep, "consultar", fallar_en_la_primera)
    agenda.vencidos(max(primero.proxima_consulta, segundo.proxima_consulta))
    primero.refresh_from_db()
    segundo.refresh_from_db()
    assert "fallo de prueba" in caplog.text and str(primero.pk) in caplog.text
    assert primero.estado == "esperando" and primero.intentos == 2 and primero.proxima_consulta == primero.aviso_en + servicios.plan()[1]
    assert segundo.estado == "esperando" and segundo.intentos == 2
    monkeypatch.setattr(cep, "consultar", lambda **consulta: (_ for _ in ()).throw(RuntimeError("otro fallo")))
    for _ in range(2):
        agenda.vencidos(primero.proxima_consulta)
        primero.refresh_from_db()
    assert primero.estado == "por_revisar"


def test_lo_que_conciliacion_resuelve_actualiza_el_comprobante(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(concepto="colegiatura"))
    elegido = servicios.registrar("recepcion", datos(), personas["op"])
    responder(abono(clave="MBAN01002612010099999999", concepto="colegiatura"))
    descartado = servicios.registrar("recepcion", datos(clave="MBAN01002612010099999999"), personas["op"])
    assert elegido.estado == descartado.estado == "por_revisar"
    conciliacion.confirmar(elegido.movimiento, ana, personas["sup"])
    conciliacion.no_es_cobro(descartado.movimiento, "No era un pago", personas["sup"])
    elegido.refresh_from_db()
    descartado.refresh_from_db()
    assert elegido.estado == "aplicado" and elegido.titular == ana and elegido.resuelto_por == personas["sup"]
    assert descartado.estado == "devuelto" and "No era un pago" in descartado.motivo
    assert not any(fila["elegir"] for fila in presentacion.filas_para(personas["sup"]))


def test_la_plantilla_exportada_conserva_el_limite_y_una_sin_credito_no_lo_borra(personas):
    rezagos.guardar_credito({"da_credito": True, "limite_importe": 150000, "limite_dias": 30, "lista_dia": 3})
    exportada = plantillas.a_json(plantillas.exportar())
    assert '"limite_monto": 150000' in exportada
    rezagos.guardar_credito({"da_credito": True, "limite_importe": 0, "limite_dias": 0, "lista_dia": 3})
    plantillas.cargar_datos(json.loads(exportada), "prueba")
    assert rezagos.credito_actual()["limite_importe"] == 150000 and rezagos.credito_actual()["limite_dias"] == 30
    sin_clave = json.loads(exportada)
    sin_clave["credito"] = {"da_credito": True}
    plantillas.cargar_datos(sin_clave, "prueba")
    assert LimiteAdeudo.actual().importe_maximo == 150000 and rezagos.credito_actual()["limite_dias"] == 30


def test_sin_credito_el_boton_de_cargo_manual_no_se_muestra(personas):
    preparar_conceptos()
    ana = activo(personas, "Ana")
    ruta = reverse("titulares:detalle", args=[ana.pk])
    assert "Cargo manual" in cliente(personas["op"]).get(ruta).content.decode()
    fijar("se_da_credito", 0)
    assert "Cargo manual" not in cliente(personas["op"]).get(ruta).content.decode()
