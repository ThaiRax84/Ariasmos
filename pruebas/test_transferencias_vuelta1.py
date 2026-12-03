from banco.models import MovimientoBancario, ReglaPagador
from cobros.models import Pago
from transferencias import agenda, cep, servicios
from transferencias.models import Comprobante

from .libro_ayudas import titular_activo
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
