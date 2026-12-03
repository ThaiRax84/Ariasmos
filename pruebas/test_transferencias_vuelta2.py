import json

from django.urls import reverse
from django.utils import timezone

from banco import conciliacion
from banco.models import MovimientoBancario
from cobros import libro
from cobros.models import Pago
from configuracion import plantillas
from rezagos import servicios as rezagos
from transferencias import servicios

from .conftest import cliente
from .libro_ayudas import titular_activo
from .test_dos_vias import importar_csv
from .test_transferencias import abono, datos, escuela  # noqa: F401

OTRA = "MBAN01002612010097654321"
TERCERA = "MBAN01002612010011112222"


def csv(movimiento, referencia, concepto, importe="2500.00"):
    return f"fecha,referencia,concepto,importe\n{movimiento.fecha:%d/%m/%Y},{referencia},{concepto},{importe}\n"


def pagos():
    return Pago.objects.filter(medio=Pago.BANCO).count()


def test_comprobante_aplicado_y_despues_el_estado_de_cuenta_sin_rastreo_queda_detenido_con_un_solo_pago(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    assert c.estado == "aplicado" and pagos() == 1
    archivo = importar_csv(personas["sup"], csv(c.movimiento, "", f"COLEGIATURA {ana.matricula}"))
    assert pagos() == 1 and archivo.otra_via == 0 and archivo.aplicados == 0
    detenido = MovimientoBancario.objects.get(importacion=archivo)
    assert detenido.estado == MovimientoBancario.POR_IDENTIFICAR and detenido.mismo_que is None and detenido.parecido_a == c.movimiento and detenido.pago_id is None
    c.refresh_from_db()
    assert c.estado == "aplicado" and c.titular == ana


def test_comprobante_por_revisar_y_despues_el_estado_de_cuenta_no_aplica_pago(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(concepto="colegiatura"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    assert c.estado == "por_revisar" and pagos() == 0
    archivo = importar_csv(personas["sup"], csv(c.movimiento, "", "colegiatura"))
    fila_del_archivo = MovimientoBancario.objects.get(importacion=archivo)
    assert pagos() == 0 and archivo.otra_via == 0
    assert fila_del_archivo.estado == MovimientoBancario.POR_IDENTIFICAR and fila_del_archivo.mismo_que is None and fila_del_archivo.parecido_a == c.movimiento


def test_estado_de_cuenta_aplicado_y_despues_el_comprobante_sin_rastreo_igual_queda_detenido_sin_otro_pago(escuela):
    personas, ana, responder, consultas = escuela
    archivo = importar_csv(personas["sup"], f"fecha,referencia,concepto,importe\n{timezone.localdate():%d/%m/%Y},{ana.matricula},colegiatura,2500.00\n")
    primero = MovimientoBancario.objects.get(importacion=archivo)
    assert primero.estado == MovimientoBancario.APLICADO and pagos() == 1
    responder(abono(referencia=ana.matricula, concepto="colegiatura"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    assert c.estado == "por_revisar" and c.titular is None and c.movimiento.parecido_a == primero and "Puede ser la misma transferencia" in c.motivo
    assert pagos() == 1 and not MovimientoBancario.objects.filter(mismo_que=primero).exists()


def test_concepto_distinto_con_mismo_titular_importe_y_fecha_no_se_aplica_solo(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    archivo = importar_csv(personas["sup"], csv(c.movimiento, "", f"pago de {ana.matricula} gracias"))
    assert pagos() == 1 and archivo.otra_via == 0 and archivo.aplicados == 0
    pendiente = MovimientoBancario.objects.get(importacion=archivo)
    assert pendiente.estado == MovimientoBancario.POR_IDENTIFICAR and pendiente.sugerencia == ana.matricula and pendiente.parecido_a == c.movimiento
    pagina = cliente(personas["sup"]).get(reverse("conciliacion:movimiento", args=[pendiente.pk])).content.decode()
    assert "Puede ser la misma transferencia que ya se registró con comprobante (recibo" in pagina and "Es el mismo movimiento" in pagina
    de_quien, seguridad = conciliacion.de_quien(pendiente, type(ana))
    assert de_quien == ana and seguridad != conciliacion.SEGURO
    cliente(personas["sup"]).post(reverse("conciliacion:mismo", args=[pendiente.pk]))
    pendiente.refresh_from_db()
    assert pendiente.estado == MovimientoBancario.MISMO and pendiente.mismo_que == c.movimiento and pagos() == 1


def test_estado_de_cuenta_primero_y_comprobante_con_otro_texto_queda_por_revisar_y_se_liga(escuela):
    personas, ana, responder, consultas = escuela
    fecha = timezone.localdate()
    archivo = importar_csv(personas["sup"], f"fecha,referencia,concepto,importe\n{fecha:%d/%m/%Y},,pago de {ana.matricula} gracias,2500.00\n")
    primero = MovimientoBancario.objects.get(importacion=archivo)
    assert primero.estado == MovimientoBancario.APLICADO
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    assert c.estado == "por_revisar" and "en el estado de cuenta (recibo" in c.motivo and pagos() == 1
    conciliacion.ligar_a_mano(c.movimiento, personas["sup"])
    c.refresh_from_db()
    assert c.estado == "aplicado" and c.titular == ana and c.movimiento == primero and pagos() == 1


def test_dos_alumnos_con_el_mismo_importe_y_dia_se_aplican_los_dos(escuela):
    personas, ana, responder, consultas = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    archivo = importar_csv(personas["sup"], csv(c.movimiento, "", f"COLEGIATURA {beto.matricula}"))
    assert archivo.aplicados == 1 and pagos() == 2
    assert Pago.objects.get(movimiento__importacion=archivo).titular == beto


def test_revertir_el_pago_devuelve_el_comprobante_a_revision_y_conciliacion_lo_actualiza(escuela):
    personas, ana, responder, consultas = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    responder(abono(concepto=f"COLEGIATURA {ana.matricula}"))
    uno = servicios.registrar("recepcion", datos(), personas["op"])
    responder(abono(clave=OTRA, monto=300000, concepto=f"COLEGIATURA {ana.matricula}"))
    dos = servicios.registrar("recepcion", datos(clave=OTRA), personas["op"])
    assert uno.estado == dos.estado == "aplicado"
    for c in (uno, dos):
        libro.revertir_pago(c.movimiento.pago, "Error de captura", personas["sup"])
        c.refresh_from_db()
        assert c.estado == "por_revisar" and c.motivo == "El pago se canceló" and c.titular is None
    conciliacion.confirmar(uno.movimiento, beto, personas["sup"])
    conciliacion.no_es_cobro(dos.movimiento, "No era un cobro", personas["sup"])
    uno.refresh_from_db()
    dos.refresh_from_db()
    assert uno.estado == "aplicado" and uno.titular == beto
    assert dos.estado == "devuelto"


def test_plantilla_con_credito_incompleto_conserva_lo_vigente(personas):
    base = json.loads(plantillas.a_json(plantillas.exportar()))
    rezagos.guardar_credito({"da_credito": True, "limite_importe": 0, "limite_dias": 0, "lista_dia": 3})
    plantillas.cargar_datos({**base, "credito": {"limite_dias": 20}}, "prueba")
    actual = rezagos.credito_actual()
    assert actual["da_credito"] and actual["lista_dia"] == 3 and actual["limite_dias"] == 20
    rezagos.guardar_credito({"da_credito": False, "limite_importe": 0, "limite_dias": 0, "lista_dia": 3})
    plantillas.cargar_datos({**base, "credito": {"lista_dia": 5, "limite_dias": 10}}, "prueba")
    assert not rezagos.credito_actual()["da_credito"] and rezagos.credito_actual()["lista_dia"] == 0
