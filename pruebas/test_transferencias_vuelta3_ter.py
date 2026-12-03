from datetime import timedelta

import pytest
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone

from banco import conciliacion
from banco.models import MovimientoBancario, ReglaPagador
from cobros.models import Pago
from configuracion.models import Parametro
from transferencias import agenda, servicios

from .banco_ayudas import cuenta_principal
from .conftest import cliente
from .libro_ayudas import titular_activo
from .test_transferencias import abono, datos, escuela  # noqa: F401
from .test_transferencias_vuelta3 import PAGADOR, comprobante, csv, de, fila, pagos, pdf, unico

DE_BETO = "012180099988877765"
IMPORTE = 100000


def pagadores_confiables(*parejas):
    Parametro.objects.update_or_create(clave="aplicar_solo_por_pagador", defaults={"valor": "1"})
    for cuenta, titular in parejas:
        ReglaPagador.objects.create(cuenta_pagador=cuenta, titular=titular, confirmaciones=5)


@pytest.mark.parametrize("texto", ["COLEGIATURA", ""])
@pytest.mark.parametrize("beto_primero", [True, False])
def test_1_dos_familias_con_el_mismo_importe_y_dia_cada_una_queda_con_un_pago(escuela, texto, beto_primero):
    personas, ana, responder, _ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    pagadores_confiables((PAGADOR, ana), (DE_BETO, beto))
    responder(abono(clave="MBAN0100261201101", monto=IMPORTE, concepto=texto, cuenta=PAGADOR))
    c = servicios.registrar("recepcion", datos(clave="MBAN0100261201101", monto=IMPORTE), personas["op"])
    assert c.estado == "aplicado" and c.titular == ana and pagos() == 1
    filas = [fila(c.movimiento.fecha, texto, IMPORTE, cuenta_pagador=PAGADOR), fila(c.movimiento.fecha, texto, IMPORTE, cuenta_pagador=DE_BETO)]
    archivo = csv(personas["sup"], *(reversed(filas) if beto_primero else filas))
    de_ana, de_beto = (archivo.lista.get(cuenta_pagador=cuenta) for cuenta in (PAGADOR, DE_BETO))
    assert de_beto.estado == MovimientoBancario.APLICADO and de_beto.pago.titular == beto
    assert de_ana.estado == MovimientoBancario.POR_IDENTIFICAR and de_ana.parecido_a == c.movimiento and "Puede ser la misma transferencia" in de_ana.motivo
    assert not MovimientoBancario.objects.filter(estado=MovimientoBancario.MISMO).exists()
    assert pagos() == 2 and Pago.objects.filter(titular=ana).count() == 1 and Pago.objects.filter(titular=beto).count() == 1


@pytest.mark.parametrize("beto_primero", [True, False])
def test_1_con_la_matricula_en_la_referencia_la_fila_gemela_se_detiene_por_la_regla_b(escuela, beto_primero):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201113", de(ana))
    assert c.estado == "aplicado"
    filas = [{**fila(c.movimiento.fecha, "COLEGIATURA"), "referencia": persona.matricula} for persona in (ana, beto)]
    archivo = csv(personas["sup"], *(reversed(filas) if beto_primero else filas))
    assert archivo.lista.get(referencia=beto.matricula).pago.titular == beto
    de_ana = archivo.lista.get(referencia=ana.matricula)
    assert de_ana.estado == MovimientoBancario.POR_IDENTIFICAR and de_ana.parecido_a == c.movimiento
    assert not MovimientoBancario.objects.filter(estado=MovimientoBancario.MISMO).exists()
    assert Pago.objects.filter(titular=beto).count() == 1 and Pago.objects.filter(titular=ana).count() == 1


def test_1_la_fila_unica_de_la_misma_familia_y_texto_no_se_liga_a_un_comprobante_sin_el_mismo_rastreo(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201102", de(ana))
    unica = unico(csv(personas["sup"], fila(c.movimiento.fecha, de(ana))))
    assert unica.estado == MovimientoBancario.POR_IDENTIFICAR and unica.parecido_a == c.movimiento and pagos() == 1


def test_1_la_fila_unica_de_la_misma_familia_y_texto_si_se_liga_a_un_estado_de_cuenta(escuela):
    personas, ana, *_ = escuela
    primera = unico(csv(personas["sup"], fila(timezone.localdate(), de(ana))))
    segunda = unico(pdf(personas["sup"], fila(primera.fecha, de(ana))))
    assert primera.estado == MovimientoBancario.APLICADO and segunda.estado == MovimientoBancario.MISMO and segunda.mismo_que == primera and pagos() == 1


@pytest.mark.parametrize("dias, ligado", [(1, True), (7, True), (8, False)])
def test_2_el_mismo_rastreo_se_liga_hasta_siete_dias_sin_depender_de_la_ventana(escuela, dias, ligado):
    personas, ana, *_ = escuela
    Parametro.objects.update_or_create(clave="dias_tolerancia_transferencia", defaults={"valor": "0"})
    c = comprobante(escuela, "MBAN0100261201103", de(ana))
    movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha + timedelta(days=dias), de(ana), rastreo="MBAN0100261201103")))
    assert pagos() == 1
    if ligado:
        assert movimiento.estado == MovimientoBancario.MISMO and movimiento.mismo_que == c.movimiento
    else:
        assert movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and movimiento.posible_duplicado and movimiento.parecido_a == c.movimiento


@pytest.mark.parametrize("escrito", ["mban 0100-261201104", "Mban0100261201104 ", "MBAN/0100.261201.104"])
def test_3_el_rastreo_se_compara_sin_espacios_guiones_ni_signos(escuela, escrito):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201104", de(ana))
    movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha, "otro texto", rastreo=escrito)))
    assert movimiento.estado == MovimientoBancario.MISMO and movimiento.mismo_que == c.movimiento and pagos() == 1


def test_4_si_la_comprobacion_falla_se_agenda_el_siguiente_intento_y_se_retoma(escuela, monkeypatch):
    personas, ana, responder, _ = escuela
    responder(abono(clave="MBAN0100261201105", concepto=de(ana), cuenta=PAGADOR))
    real = servicios._resolver
    llamadas = []

    def ocupada(c):
        llamadas.append(c.pk)
        if len(llamadas) == 1:
            raise OperationalError("database is locked")
        return real(c)

    monkeypatch.setattr(servicios, "_resolver", ocupada)
    c = servicios.registrar("recepcion", datos(clave="MBAN0100261201105"), personas["op"])
    assert c.estado == "esperando" and c.proxima_consulta is not None and c.intentos == 1 and "fallo" in c.motivo
    agenda.vencidos(c.proxima_consulta)
    c.refresh_from_db()
    assert c.estado == "aplicado" and pagos() == 1


def test_4_un_comprobante_que_nunca_se_comprobo_queda_vencido_y_el_reintento_lo_comprueba(escuela, monkeypatch):
    personas, ana, responder, _ = escuela
    responder(abono(clave="MBAN0100261201106", concepto=de(ana), cuenta=PAGADOR))
    original = servicios.comprobar
    monkeypatch.setattr(servicios, "comprobar", lambda c: (_ for _ in ()).throw(OperationalError("database is locked")))
    with pytest.raises(OperationalError):
        servicios.registrar("recepcion", datos(clave="MBAN0100261201106"), personas["op"])
    colgado = servicios.Comprobante.objects.get(clave_rastreo="MBAN0100261201106")
    assert colgado.estado == "esperando" and colgado.intentos == 0 and colgado.proxima_consulta is not None
    monkeypatch.setattr(servicios, "comprobar", original)
    reintento = servicios.registrar("recepcion", datos(clave="MBAN0100261201106"), personas["op"])
    assert reintento.pk == colgado.pk and reintento.estado == "aplicado" and pagos() == 1
    assert servicios.Comprobante.objects.count() == 1


@pytest.mark.parametrize("escrita", ["****4558", "0121-8001-1223-3445-58", "XXXXXXXXXXXXXX4558"])
def test_5_la_cuenta_del_pagador_enmascarada_o_con_guiones_se_reconoce(escuela, escrita):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201107", de(ana))
    movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha, de(beto), cuenta_pagador=escrita)))
    assert movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and movimiento.parecido_a == c.movimiento and pagos() == 1


def test_5_una_cuenta_corta_distinta_o_vacia_no_cuenta_como_la_misma(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201108", de(ana))
    for cuenta, nombre in (("", "Beto"), ("58", "Carlos"), ("****9999", "Diana")):
        otro = titular_activo(personas["op"], personas["sup"], nombre)
        movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha, de(otro), cuenta_pagador=cuenta)))
        assert movimiento.estado == MovimientoBancario.APLICADO
        assert MovimientoBancario.objects.filter(pk=movimiento.pk).update(estado=MovimientoBancario.NO_COBRO) == 1


def test_6_la_ventana_se_mide_contra_el_miembro_del_grupo_mas_cercano(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201109", de(ana))
    dia = c.movimiento.fecha
    pdf(personas["sup"], fila(dia + timedelta(days=3), de(ana), rastreo="MBAN0100261201109"))
    lejano = unico(csv(personas["sup"], fila(dia + timedelta(days=5), de(ana))))
    assert lejano.estado == MovimientoBancario.POR_IDENTIFICAR and lejano.parecido_a == c.movimiento and pagos() == 1


def test_7_proponer_con_parecido_sin_es_otro_pago_muestra_el_aviso_y_no_dice_registrada(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201110", de(ana))
    detenido = unico(csv(personas["sup"], fila(c.movimiento.fecha, f"pago de {ana.matricula} gracias")))
    op = cliente(personas["sup"])
    url = reverse("conciliacion:proponer", args=[detenido.pk])
    sin = op.post(url, {"matricula": ana.matricula}, follow=True).content.decode()
    detenido.refresh_from_db()
    assert "Propuesta registrada" not in sin and "Puede ser la misma transferencia" in sin and detenido.propuesta_id is None
    con = op.post(url, {"matricula": ana.matricula, "es_otro_pago": "si"}, follow=True).content.decode()
    detenido.refresh_from_db()
    assert "Propuesta registrada" in con and detenido.propuesta == ana


def test_8_el_posible_duplicado_trae_parecido_a_y_se_puede_ligar_a_mano(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201111", de(ana))
    dudoso = unico(pdf(personas["sup"], fila(c.movimiento.fecha + timedelta(days=10), de(ana), rastreo="MBAN0100261201111")))
    assert dudoso.posible_duplicado and dudoso.parecido_a == c.movimiento and "Puede ser la misma transferencia" in dudoso.motivo
    conciliacion.ligar_a_mano(dudoso, personas["sup"])
    dudoso.refresh_from_db()
    assert dudoso.estado == MovimientoBancario.MISMO and dudoso.mismo_que == c.movimiento and pagos() == 1


def test_8_una_fila_sin_a_quien_aplicarse_pero_con_texto_igual_al_de_un_grupo_trae_parecido_a(escuela):
    personas, *_ = escuela
    dia = timezone.localdate()
    raiz = unico(csv(personas["sup"], fila(dia, "abono sin nombre")))
    desde_pdf = unico(pdf(personas["sup"], fila(dia, "abono sin nombre")))
    assert desde_pdf.parecido_a == raiz and "Puede ser la misma transferencia" in desde_pdf.motivo
    assert cuenta_principal() is not None and pagos() == 0


def test_8_con_varios_grupos_candidatos_la_fila_sin_a_quien_aplicarse_no_apunta_a_ninguno(escuela):
    personas, *_ = escuela
    dia = timezone.localdate()
    unico(csv(personas["sup"], fila(dia, "abono sin nombre")))
    otra = unico(csv(personas["sup"], {**fila(dia, "abono sin nombre"), "descripcion": "otra descripcion"}))
    assert otra.estado == MovimientoBancario.POR_IDENTIFICAR and otra.parecido_a is None
    ambigua = unico(pdf(personas["sup"], fila(dia, "abono sin nombre")))
    assert ambigua.estado == MovimientoBancario.POR_IDENTIFICAR and ambigua.parecido_a is None and pagos() == 0


def test_9_al_liberar_el_comprobante_detenido_por_parecido_cambia_su_motivo(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    csv(personas["sup"], fila(dia, de(ana)))
    pdf(personas["sup"], fila(dia, de(ana)))
    Parametro.objects.update_or_create(clave="tope_pago_carpeta", defaults={"valor": "1000"})
    tardio = comprobante(escuela, "MBAN0100261201112", f"pago de {ana.matricula} gracias")
    assert tardio.estado == "por_revisar" and "Puede ser la misma transferencia" not in tardio.motivo
    conciliacion.liberar(tardio.movimiento.importacion, personas["sup"])
    tardio.refresh_from_db()
    assert tardio.estado == "por_revisar" and "Puede ser la misma transferencia" in tardio.motivo and pagos() == 1
