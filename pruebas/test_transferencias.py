import re
from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from banco.models import MovimientoBancario
from cobros.models import Pago
from configuracion.trabajador import TAREAS
from transferencias import agenda, cep, servicios
from transferencias.models import Comprobante

from .conftest import cliente
from .banco_ayudas import CLABE, cuenta_principal
from .libro_ayudas import preparar_conceptos, titular_activo
from .test_topes_banco import GRANDE, fijar_topes

CLAVE = "MBAN01002612010012345678"
EMISOR = "40012"
ZONA = cep.ZONA_BANXICO


def abono(clave=CLAVE, monto=250000, concepto="", referencia="", cuenta="012180011223344558"):
    return cep.Resultado(
        cep.CONFIRMADO, clave_rastreo=clave, referencia=referencia, abono=datetime.now(ZONA), monto=monto, concepto=concepto,
        ordenante=cep.Cuenta(nombre="Persona ficticia", banco="BBVA", cuenta=cuenta), beneficiario=cep.Cuenta(cuenta=CLABE),
    )


def datos(clave=CLAVE, monto=250000):
    return {"clave_rastreo": clave, "monto": monto, "emisor": EMISOR, "fecha": timezone.localdate()}


@pytest.fixture
def escuela(personas, monkeypatch):
    preparar_conceptos()
    cuenta_principal()
    fijar_topes(GRANDE)
    ana = titular_activo(personas["op"], personas["sup"], "Ana")
    consultas = []

    def responder(resultado):
        monkeypatch.setattr(cep, "consultar", lambda **consulta: consultas.append(consulta) or resultado)

    monkeypatch.setattr(agenda.threading, "Timer", lambda espera, funcion: type("T", (), {"start": lambda s: consultas.append(("timer", espera)), "daemon": False})())
    return personas, ana, responder, consultas


def test_el_pago_comprobado_se_aplica_con_el_monto_comprobado_y_una_clave_repetida_no(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(monto=250000, concepto=f"COLEGIATURA {ana.matricula}"))
    primero = servicios.registrar("recepcion", datos(monto=99900), personas["op"])
    assert primero.estado == "aplicado" and primero.titular == ana and primero.monto_centavos == 250000
    pago = Pago.objects.get(titular=ana, medio=Pago.BANCO)
    assert pago.importe == 250000 and primero.movimiento.pago == pago
    repetido = servicios.registrar("recepcion", datos(clave=" mban0100 2612010012345678 "), personas["op"])
    assert repetido.estado == "ya_registrado" and repetido.clave_rastreo == "" and CLAVE in repetido.motivo
    assert Pago.objects.filter(medio=Pago.BANCO).count() == 1 and len([c for c in consultas if isinstance(c, dict)]) == 1


def test_lo_que_no_se_refleja_sigue_el_plan_y_al_agotarse_pasa_a_revision(escuela, monkeypatch):
    personas, ana, responder, consultas = escuela
    responder(cep.Resultado(cep.PENDIENTE, clave_rastreo=CLAVE, monto=250000))
    c = servicios.registrar("recepcion", datos(), personas["op"])
    plan = servicios.plan()
    assert c.estado == "esperando" and c.proxima_consulta == c.aviso_en + plan[0] and ("timer", pytest.approx(300, abs=5)) in consultas
    for numero in range(len(plan)):
        c.refresh_from_db()
        assert c.estado == "esperando" and c.intentos == numero + 1
        agenda.vencidos(c.proxima_consulta)
    c.refresh_from_db()
    assert c.estado == "por_revisar" and c.intentos == len(plan)
    assert len([q for q in consultas if isinstance(q, dict)]) == len(plan) + 1
    assert all(nombre != "transferencias" for nombre, *_ in TAREAS)
    assert not MovimientoBancario.objects.exists()


def test_lo_que_no_trae_matricula_queda_por_revisar_sin_pago_y_un_sobrante_no_se_retiene(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(monto=250000, concepto="colegiatura"))
    sin_alumno = servicios.registrar("recepcion", datos(), personas["op"])
    assert sin_alumno.estado == "por_revisar" and "Conciliación" in sin_alumno.motivo and sin_alumno.titular is None
    assert sin_alumno.movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and not Pago.objects.filter(medio=Pago.BANCO).exists()
    responder(abono(clave="MBAN01002612010099999999", monto=99000000, concepto=ana.matricula))
    de_mas = servicios.registrar("recepcion", datos(clave="MBAN01002612010099999999", monto=1000), personas["op"])
    assert de_mas.estado == "aplicado" and Pago.objects.get(titular=ana, importe=99000000).medio == Pago.BANCO
    assert not de_mas.movimiento.retencion


def test_pantallas_de_transferencias_permisos_registro_y_textos(escuela):
    personas, ana, responder, consultas = escuela
    responder(abono(monto=250000, concepto=f"COLEGIATURA {ana.matricula}"))
    operador = cliente(personas["op"])
    envio = {"clave_rastreo": " mban0100 2612010012345678 ", "monto": "2,500.00", "emisor": EMISOR, "fecha": timezone.localdate().isoformat()}
    assert operador.post(reverse("transferencias:lista"), envio).status_code == 302
    lista = operador.get(reverse("transferencias:lista")).content.decode()
    assert ana.nombre_completo in lista and "Confirmado" in lista and "$2,500.00" in lista
    assert operador.get(reverse("transferencias:configuracion")).status_code == 403
    paginas = [lista, cliente(personas["dir"]).get(reverse("transferencias:configuracion")).content.decode(), operador.get(reverse("titulares:ficha_pago", args=[ana.pk])).content.decode()]
    assert all(not re.search("banxico|comisi|cuesta|costo", pagina, re.I) for pagina in paginas)
    assert "Total a pagar" in paginas[2] and ana.matricula in paginas[2]
