import pytest

from banco.models import MovimientoBancario, ReglaPagador
from cobros.models import Cargo, ConceptoCobro, Pago
from solicitudes import motor
from solicitudes.models import Solicitud
from transferencias import agenda, cep, servicios
from transferencias.models import Comprobante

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
