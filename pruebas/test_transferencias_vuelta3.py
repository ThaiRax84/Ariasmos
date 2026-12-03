import itertools
import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from auditoria.models import Evento
from banco import conciliacion
from banco.models import Importacion, MovimientoBancario
from cobros import libro
from cobros.models import Pago
from configuracion.models import Parametro
from transferencias import servicios

from .banco_ayudas import cuenta_principal
from .conftest import cliente
from .libro_ayudas import familia_con_dos, titular_activo
from .test_transferencias import abono, datos, escuela  # noqa: F401

PDF = {"periodo_inicio": None, "periodo_fin": None}
OTRA = "MBAN01002612010097654321"
TERCERA = "MBAN01002612010011112222"
PAGADOR = "012180011223344558"
_huellas = itertools.count(1)


def fila(fecha, texto="", importe=250000, rastreo="", cuenta_pagador="", clase="archivo"):
    return {
        "fecha": fecha.isoformat(), "folio": "", "descripcion": texto, "importe": importe, "saldo": None, "sentido": "abono", "clase": clase, "hora": "",
        "banco_origen": "", "cuenta_pagador": cuenta_pagador, "nombre_pagador": "", "rastreo": rastreo, "referencia": "", "concepto": texto, "huella": f"v3-{next(_huellas)}",
    }


def csv(usuario, *filas, origen=Importacion.MANUAL):
    return conciliacion.importar(cuenta_principal(), list(filas), Importacion.ARCHIVO, "movs.csv", "0" * 64, usuario, origen=origen, retener_excedente=False)


def pdf(usuario, *filas):
    return conciliacion.importar(cuenta_principal(), [{**f, "clase": "spei"} for f in filas], Importacion.ESTADO_PDF, "estado.pdf", "0" * 64, usuario, PDF)


def pagos():
    return Pago.objects.filter(medio=Pago.BANCO).count()


def comprobante(escuela, clave, texto, monto=250000):
    personas, ana, responder, _ = escuela
    responder(abono(clave=clave, monto=monto, concepto=texto, cuenta=PAGADOR))
    return servicios.registrar("recepcion", datos(clave=clave, monto=monto), personas["op"])


def de(ana, nombre="COLEGIATURA"):
    return f"{nombre} {ana.matricula}"


def unico(importacion):
    return importacion.lista.get()


@pytest.mark.parametrize("mismo_texto", [True, False])
def test_v1_comprobante_pdf_y_csv_son_un_solo_pago(escuela, mismo_texto):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201001", de(ana))
    dia = c.movimiento.fecha
    pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201001"))
    texto = de(ana) if mismo_texto else f"pago de {ana.matricula} gracias"
    tercero = unico(csv(personas["sup"], fila(dia, texto)))
    assert pagos() == 1
    assert tercero.estado == (MovimientoBancario.MISMO if mismo_texto else MovimientoBancario.POR_IDENTIFICAR)
    assert tercero.mismo_que == c.movimiento if mismo_texto else tercero.parecido_a == c.movimiento


def test_v2_pdf_comprobante_y_csv_son_un_solo_pago(escuela):
    personas, ana, *_ = escuela
    primero = unico(pdf(personas["sup"], fila(timezone.localdate(), de(ana), rastreo="MBAN0100261201002")))
    assert primero.estado == MovimientoBancario.APLICADO and pagos() == 1
    c = comprobante(escuela, "MBAN0100261201002", de(ana))
    assert c.estado == "aplicado" and c.movimiento == primero and pagos() == 1
    otro = unico(csv(personas["sup"], fila(primero.fecha, f"abono de {ana.matricula}")))
    assert otro.estado == MovimientoBancario.POR_IDENTIFICAR and otro.parecido_a == primero and pagos() == 1


def retener_todo_pago_grande():
    Parametro.objects.update_or_create(clave="tope_pago_carpeta", defaults={"valor": "1000"})


def test_v3_csv_pdf_y_comprobante_retenido_no_paga_otra_vez_al_liberar(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    raiz = unico(csv(personas["sup"], fila(dia, de(ana))))
    pdf(personas["sup"], fila(dia, de(ana)))
    retener_todo_pago_grande()
    tardio = comprobante(escuela, "MBAN0100261201003", f"pago de {ana.matricula} gracias")
    assert tardio.estado == "por_revisar" and tardio.movimiento.retenido and pagos() == 1
    conciliacion.liberar(tardio.movimiento.importacion, personas["sup"])
    tardio.movimiento.refresh_from_db()
    assert tardio.movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and tardio.movimiento.parecido_a == raiz and pagos() == 1


@pytest.mark.parametrize("gemelo_primero", [True, False])
def test_v4_liberar_un_retenido_cuyo_gemelo_ya_se_aplico_no_paga_otra_vez(escuela, gemelo_primero):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    retener_todo_pago_grande()
    if gemelo_primero:
        csv(personas["sup"], fila(dia, de(ana)))
    retenido = unico(csv(None, fila(dia, f"un pago de {ana.matricula} hoy"), origen=Importacion.CARPETA))
    if not gemelo_primero:
        Parametro.objects.filter(clave="tope_pago_carpeta").delete()
        csv(personas["sup"], fila(dia, de(ana)))
    assert retenido.retenido
    conciliacion.liberar(retenido.importacion, personas["sup"])
    retenido.refresh_from_db()
    assert retenido.estado == MovimientoBancario.POR_IDENTIFICAR and retenido.parecido_a_id is not None and pagos() == int(gemelo_primero)


@pytest.mark.parametrize("dias, resultado", [(1, "detenido"), (3, "detenido"), (4, "aplicado")])
def test_v5_la_ventana_de_fechas_separa_lo_que_se_parece_de_otro_pago(escuela, dias, resultado):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201005", de(ana))
    movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha + timedelta(days=dias), de(ana))))
    if resultado == "detenido":
        assert movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and movimiento.parecido_a == c.movimiento and pagos() == 1
    else:
        assert movimiento.estado == MovimientoBancario.APLICADO and pagos() == 2


def test_v6_pendiente_sugerido_a_un_hermano_y_comprobante_del_otro_no_se_aplica_solo(escuela):
    personas, ana, responder, _ = escuela
    familia, uno, hermano = familia_con_dos(personas["op"], personas["sup"])
    dia = timezone.localdate()
    pendiente = unico(csv(personas["sup"], fila(dia, "abono sin nombre")))
    MovimientoBancario.objects.filter(pk=pendiente.pk).update(sugerencia=uno.matricula)
    c = comprobante(escuela, "MBAN0100261201006", de(hermano))
    assert c.estado == "por_revisar" and pagos() == 0
    assert c.movimiento.parecido_a == pendiente and c.movimiento.sugerencia == hermano.matricula


def test_v7_alumnos_de_familias_distintas_con_el_mismo_importe_y_dia_se_aplican_los_dos(escuela):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201007", de(ana))
    csv(personas["sup"], fila(c.movimiento.fecha, de(beto)))
    assert pagos() == 2


def test_v8_dos_transferencias_reales_iguales_de_una_familia_no_se_pierden_ni_se_duplican(escuela):
    personas, ana, *_ = escuela
    uno = comprobante(escuela, "MBAN0100261201008", de(ana))
    dos = comprobante(escuela, OTRA, de(ana))
    assert uno.estado == dos.estado == "aplicado" and pagos() == 2
    dia = uno.movimiento.fecha
    estado = pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201008"), fila(dia, de(ana), rastreo=OTRA))
    assert estado.otra_via == 2 and pagos() == 2
    archivo = csv(personas["sup"], fila(dia, de(ana)), fila(dia, de(ana)))
    assert archivo.lista.filter(estado=MovimientoBancario.POR_IDENTIFICAR, parecido_a__isnull=False, pago__isnull=True).count() == 2 and pagos() == 2


def test_v9_ligar_a_mano_solo_contra_un_grupo_vivo(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201009", de(ana))
    dia = c.movimiento.fecha
    libro.revertir_pago(c.movimiento.pago, "Error", personas["sup"])
    muerto = unico(csv(personas["sup"], fila(dia, f"pago de {ana.matricula} gracias")))
    assert muerto.parecido_a == c.movimiento
    conciliacion.no_es_cobro(c.movimiento, "No era un cobro", personas["sup"])
    with pytest.raises(conciliacion.ErrorConciliacion):
        conciliacion.ligar_a_mano(muerto, personas["sup"])


def test_v9_ligar_a_mano_contra_un_grupo_ya_confirmado_por_el_pdf_se_permite(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201010", de(ana))
    dia = c.movimiento.fecha
    pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201010"))
    tercero = unico(csv(personas["sup"], fila(dia, f"pago de {ana.matricula} gracias")))
    assert tercero.parecido_a == c.movimiento
    conciliacion.ligar_a_mano(tercero, personas["sup"])
    tercero.refresh_from_db()
    assert tercero.estado == MovimientoBancario.MISMO and tercero.mismo_que == c.movimiento and pagos() == 1


def test_ligar_a_mano_no_junta_dos_movimientos_de_la_misma_via(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201011", de(ana))
    dia = c.movimiento.fecha
    primero = unico(csv(personas["sup"], fila(dia, f"pago de {ana.matricula} gracias")))
    otro = unico(csv(personas["sup"], fila(dia, f"cobro de {ana.matricula}")))
    MovimientoBancario.objects.filter(pk=otro.pk).update(parecido_a=primero)
    with pytest.raises(conciliacion.ErrorConciliacion, match="misma vía"):
        conciliacion.ligar_a_mano(otro, personas["sup"])


def test_v10_mismo_rastreo_con_otro_importe_no_se_aplica(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201012", de(ana))
    raro = unico(pdf(personas["sup"], fila(c.movimiento.fecha, de(ana, "ABONO"), importe=300000, rastreo="MBAN0100261201012")))
    assert raro.posible_duplicado and raro.estado == MovimientoBancario.POR_IDENTIFICAR and pagos() == 1


def test_v11_el_mismo_archivo_con_otra_columna_y_carpeta_contra_manual_no_pagan_dos_veces(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    csv(personas["sup"], fila(dia, de(ana)))
    repetido = unico(csv(personas["sup"], {**fila(dia, de(ana)), "descripcion": "otra descripcion"}))
    de_carpeta = unico(csv(None, fila(dia, de(ana)), origen=Importacion.CARPETA))
    assert pagos() == 1
    assert repetido.parecido_a_id is not None and repetido.estado == MovimientoBancario.POR_IDENTIFICAR
    assert de_carpeta.estado == MovimientoBancario.POR_IDENTIFICAR and de_carpeta.parecido_a_id is not None


def test_v12_un_pago_cancelado_conserva_la_sugerencia_y_el_csv_de_esa_transferencia_no_se_aplica_solo(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201013", de(ana))
    libro.revertir_pago(c.movimiento.pago, "Error", personas["sup"])
    c.movimiento.refresh_from_db()
    assert c.movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and c.movimiento.sugerencia == ana.matricula
    nuevo = unico(csv(personas["sup"], fila(c.movimiento.fecha, f"pago de {ana.matricula} gracias")))
    assert nuevo.estado == MovimientoBancario.POR_IDENTIFICAR and nuevo.parecido_a == c.movimiento
    assert not MovimientoBancario.objects.filter(estado=MovimientoBancario.APLICADO).exists()


def test_v13_misma_cuenta_del_pagador_atribuida_a_otra_familia_no_se_aplica_sola(escuela):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201014", de(ana))
    fila_de_beto = unico(pdf(personas["sup"], fila(c.movimiento.fecha, de(beto), cuenta_pagador=PAGADOR)))
    assert fila_de_beto.estado == MovimientoBancario.POR_IDENTIFICAR and fila_de_beto.parecido_a == c.movimiento and pagos() == 1


def test_v14_aplicar_a_mano_con_parecido_exige_es_otro_pago(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201015", de(ana))
    detenido = unico(csv(personas["sup"], fila(c.movimiento.fecha, f"pago de {ana.matricula} gracias")))
    sup = cliente(personas["sup"])
    pagina = sup.get(reverse("conciliacion:movimiento", args=[detenido.pk])).content.decode()
    assert "Es otro pago: aplicarlo" in pagina and "Es el mismo movimiento" in pagina
    respuesta = sup.post(reverse("conciliacion:confirmar", args=[detenido.pk]), {"matricula": ana.matricula})
    assert respuesta.status_code == 302 and "matricula=" in respuesta.url and pagos() == 1
    with pytest.raises(conciliacion.ErrorParecido):
        conciliacion.proponer(detenido, ana, personas["op"])
    sup.post(reverse("conciliacion:confirmar", args=[detenido.pk]), {"matricula": ana.matricula, "es_otro_pago": "si"})
    detenido.refresh_from_db()
    assert detenido.estado == MovimientoBancario.APLICADO and pagos() == 2
    evento = Evento.objects.filter(accion="movimiento_es_otro_pago").get()
    assert evento.usuario == personas["sup"] and evento.datos["parecido_a"] == c.movimiento.pk


def test_v15_un_segundo_pago_real_dos_dias_despues_queda_detenido_y_se_aplica_con_es_otro_pago(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201016", de(ana))
    segundo = unico(csv(personas["sup"], fila(c.movimiento.fecha + timedelta(days=2), de(ana))))
    assert segundo.estado == MovimientoBancario.POR_IDENTIFICAR and segundo.mismo_que_id is None and segundo.parecido_a == c.movimiento
    assert "Puede ser la misma transferencia" in segundo.motivo and len(segundo.motivo) > 40
    conciliacion.confirmar(segundo, ana, personas["sup"], es_otro_pago=True)
    assert pagos() == 2 and Pago.objects.filter(titular=ana, medio=Pago.BANCO).count() == 2


def test_la_vista_previa_cuenta_lo_que_caera_en_la_regla_b_como_para_revisar(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201017", de(ana))
    movimientos = [fila(c.movimiento.fecha, f"pago de {ana.matricula} gracias"), fila(c.movimiento.fecha, "sin pista", importe=1500)]
    resumen = conciliacion.vista_previa(cuenta_principal(), movimientos, Importacion.ARCHIVO)
    assert resumen["automaticos"] == 0 and resumen["sugeridos"] == 1 and resumen["sin_pista"] == 1


def test_la_tolerancia_de_transferencia_es_un_parametro_de_cero_a_siete(escuela):
    personas, ana, *_ = escuela
    from configuracion.formularios import FormularioParametros
    from configuracion.models import parametro

    assert parametro("dias_tolerancia_transferencia") == 3
    valores = {clave: campo.initial for clave, campo in FormularioParametros().fields.items()}
    assert not FormularioParametros({**valores, "dias_tolerancia_transferencia": 8}).is_valid()
    assert FormularioParametros({**valores, "dias_tolerancia_transferencia": 7}).is_valid()
    Parametro.objects.update_or_create(clave="dias_tolerancia_transferencia", defaults={"valor": "0"})
    c = comprobante(escuela, "MBAN0100261201018", de(ana))
    unico(csv(personas["sup"], fila(c.movimiento.fecha + timedelta(days=1), de(ana))))
    assert pagos() == 2


def test_la_base_toma_el_candado_de_escritura_al_abrir_la_transaccion():
    assert connection.settings_dict["OPTIONS"]["transaction_mode"] == "IMMEDIATE"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("repeticion", range(3))
def test_el_comprobante_y_el_estado_de_cuenta_a_la_vez_dejan_un_solo_pago(escuela, repeticion):
    personas, ana, responder, _ = escuela
    dia = timezone.localdate()
    responder(abono(clave=f"MBAN010026120100{repeticion}", concepto=de(ana), cuenta=PAGADOR))
    barrera = threading.Barrier(2)
    errores = []

    def comprobar():
        try:
            barrera.wait()
            servicios.registrar("recepcion", datos(clave=f"MBAN010026120100{repeticion}"), personas["op"])
        except Exception as error:
            errores.append(error)
        finally:
            connection.close()

    def importar():
        try:
            barrera.wait()
            csv(personas["sup"], fila(dia, de(ana)))
        except Exception as error:
            errores.append(error)
        finally:
            connection.close()

    hilos = [threading.Thread(target=comprobar), threading.Thread(target=importar)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores, errores
    assert pagos() == 1
