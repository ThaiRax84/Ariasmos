import re
import threading
import unicodedata
from datetime import timedelta

import pytest
from django.conf import settings
from django.db import connection
from django.db.models import Sum
from django.test import Client
from django.urls import reverse

from banco.models import Importacion, MovimientoBancario
from cobros import libro
from cobros.models import Aplicacion, Cargo, ConceptoCobro, Pago
from configuracion import trabajador
from configuracion.models import Negocio, Parametro, hoy_negocio, parametro
from cuentas.models import PermisoRol, Rol
from inventario.models import Articulo, Venta
from pruebas.conftest import cliente, nuevo_usuario
from pruebas.libro_ayudas import titular_activo
from pruebas.test_asistente import paso_inicio
from rezagos.models import VALOR, LimiteAdeudo
from selladas.asistente.test_enter_y_autenticador import destino
from solicitudes.models import Solicitud
from tarifas.models import TarifaAgrupacion
from titulares.models import Agrupacion, Familia

from .conftest import CLABE, fijar

BBVA = "40012"
INICIO = reverse("asistente:inicio")
TAREAS_ANTES = (
    "generar_cargos", "generar_recargos", "caducar_solicitudes", "depurar_equipos", "depurar_cargas", "carpeta_banco", "cifrar_secretos",
    "generar_cortes_mayores", "cerrar_cortes_vencidos", "lista_cobranza", "entregar_cortes", "respaldo", "prueba_respaldo", "verificar_bitacora",
    "actualizaciones", "licencia", "mensajes", "avisos",
)
PROHIBIDAS = re.compile(r"banxico|\bcomision|\bcuestan?\b|\bcostos?\b")


def alumno(personas, nombre, familia=None):
    return titular_activo(personas["op"], personas["sup"], nombre, familia)


def pesos(centavos):
    return f"{centavos // 100}.{centavos % 100:02d}"


def datos_de(clave, monto, emisor=BBVA):
    datos = {"clave_rastreo": clave, "monto": monto, "fecha": hoy_negocio().isoformat()}
    if emisor:
        datos["emisor"] = emisor
    return datos


def recibir(c, clave, monto, emisor=BBVA, seguir=False):
    respuesta = c.post(reverse("transferencias:lista"), datos_de(clave, monto, emisor), follow=seguir)
    assert respuesta.status_code < 500, (clave, respuesta.status_code)
    return respuesta


# El primero que se registró con esa clave; un duplicado puede guardarse con la clave vacía o repetida, según el diseño.
def comprobante(clave):
    from transferencias.models import Comprobante

    hecho = Comprobante.objects.filter(clave_rastreo=clave).order_by("pk").first()
    assert hecho is not None, f"No se guardó un comprobante con la clave {clave}"
    return hecho


def estados():
    from transferencias.models import Comprobante

    return sorted(Comprobante.objects.values_list("estado", flat=True))


def llano(html):
    return "".join(c for c in unicodedata.normalize("NFD", html) if unicodedata.category(c) != "Mn").lower()


def test_1_sin_permiso_no_se_registra_ni_se_consulta(negocio, cep_falso):
    from transferencias.models import Comprobante

    personas = negocio
    ana = alumno(personas, "Ana")
    cep_falso.responder("confirmado", concepto=f"COLEGIATURA {ana.matricula}")
    PermisoRol.objects.filter(rol=personas["op"].rol, permiso="registrar_transferencias").delete()
    assert "registrar_transferencias" not in personas["op"].rol.permisos()
    ruta = reverse("transferencias:lista")
    c = cliente(personas["op"])
    assert c.get(ruta).status_code == 403
    assert c.post(ruta, datos_de("MBAN01002612010000001", "500.00")).status_code == 403
    assert c.post(ruta, {"clave_rastreo": "MBAN01002612010000001", "monto": "500.00"}).status_code == 403
    assert not Comprobante.objects.exists()
    assert cep_falso.llamadas == []
    assert not Pago.objects.exists() and not MovimientoBancario.objects.exists()
    assert cliente(personas["sup"]).get(ruta).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_2_misma_clave_o_envios_simultaneos_dan_un_solo_pago(negocio, cep_falso):
    personas = negocio
    ana = alumno(personas, "Ana")
    cep_falso.responder("confirmado", concepto=f"COLEGIATURA {ana.matricula}")

    recibir(cliente(personas["op"]), " mban0100 2612010000123 ", "300.00")
    assert comprobante("MBAN01002612010000123").estado == "aplicado"
    assert len(cep_falso.llamadas) == 1
    recibir(cliente(personas["sup"]), "MBAN01002612010000123", "300.00")
    assert Pago.objects.count() == 1 and MovimientoBancario.objects.count() == 1
    assert estados() == ["aplicado", "ya_registrado"]
    assert len(cep_falso.llamadas) == 1, "Una clave ya registrada no se vuelve a comprobar"

    clientes = [cliente(personas["op"]), cliente(personas["op2"])]
    for c in clientes:
        c.raise_request_exception = False
    barrera = threading.Barrier(len(clientes))
    respuestas, errores = [], []

    def enviar(c):
        try:
            barrera.wait()
            respuestas.append(c.post(reverse("transferencias:lista"), datos_de("BNET01002612010000777", "200.00")))
        except Exception as error:
            errores.append(error)
        finally:
            connection.close()

    hilos = [threading.Thread(target=enviar, args=(c,)) for c in clientes]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores, errores
    assert [r.status_code < 500 for r in respuestas] == [True, True], [r.status_code for r in respuestas]
    assert sorted(Pago.objects.values_list("importe", flat=True)) == [20000, 30000]
    assert MovimientoBancario.objects.count() == 2
    assert estados() == ["aplicado", "aplicado", "ya_registrado", "ya_registrado"]


def test_3_no_encontrada_o_que_no_coincide_no_crea_pago_ni_movimiento(negocio, cep_falso):
    personas = negocio
    ana = alumno(personas, "Ana")
    c = cliente(personas["op"])
    casos = {
        "MBAN01002612010000301": {"estado": "no_encontrado"},
        "MBAN01002612010000302": {"estado": "no_disponible", "motivo": "no_coincide"},
        "MBAN01002612010000303": {"estado": "confirmado", "cuenta": "002180700000000003"},
    }
    for clave, respuesta in casos.items():
        cep_falso.responder(concepto=f"COLEGIATURA {ana.matricula}", **respuesta)
        recibir(c, clave, "500.00")
        hecho = comprobante(clave)
        assert hecho.estado != "aplicado", (clave, hecho.estado)
        assert hecho.movimiento_id is None and hecho.titular_id is None, clave
    assert len(cep_falso.llamadas) == len(casos)
    assert not Pago.objects.exists()
    assert not MovimientoBancario.objects.exists() and not Importacion.objects.exists()


def test_4_se_aplica_el_monto_comprobado_y_no_el_tecleado(negocio, cep_falso):
    personas = negocio
    ana = alumno(personas, "Ana")
    c = cliente(personas["op"])
    casos = {"MBAN01002612010000401": ("900.00", 30000), "MBAN01002612010000402": ("10.00", 25000)}
    for clave, (tecleado, comprobado) in casos.items():
        cep_falso.responder("confirmado", monto=comprobado, concepto=f"COLEGIATURA {ana.matricula}")
        recibir(c, clave, tecleado)
        hecho = comprobante(clave)
        assert hecho.estado == "aplicado", (clave, hecho.estado, hecho.motivo)
        assert hecho.monto_centavos == comprobado
        assert hecho.movimiento.importe == comprobado
        assert Pago.objects.get(movimiento=hecho.movimiento).importe == comprobado
    assert [l["monto"] for l in cep_falso.llamadas] == [90000, 1000]
    assert sorted(Pago.objects.values_list("importe", flat=True)) == [25000, 30000]


def test_5_matricula_en_el_concepto_aplica_y_dos_matriculas_distintas_quedan_por_revisar(negocio, cep_falso):
    personas = negocio
    ana, beto, carla = alumno(personas, "Ana"), alumno(personas, "Beto"), alumno(personas, "Carla")
    c = cliente(personas["op"])

    cep_falso.responder("confirmado", concepto=f"COLEGIATURA {ana.matricula}")
    recibir(c, "MBAN01002612010000501", "400.00")
    aplicado = comprobante("MBAN01002612010000501")
    assert aplicado.estado == "aplicado", aplicado.motivo
    assert aplicado.titular_id == ana.pk
    assert list(Pago.objects.values_list("titular", "importe")) == [(ana.pk, 40000)]
    assert aplicado.movimiento.pago.titular_id == ana.pk

    cep_falso.responder("confirmado", referencia=beto.matricula, concepto=f"PAGO {carla.matricula}")
    recibir(c, "MBAN01002612010000502", "400.00")
    dudoso = comprobante("MBAN01002612010000502")
    assert dudoso.estado == "por_revisar", (dudoso.estado, dudoso.motivo)
    assert Pago.objects.count() == 1
    assert not Pago.objects.filter(titular__in=[beto, carla]).exists()


def test_6_sobrante_comprobado_va_a_hermanos_y_a_saldo_a_favor_sin_retener(negocio, cep_falso):
    personas = negocio
    familia = Familia.objects.create(nombre="Familia Prueba")
    ana, beto = alumno(personas, "Ana", familia), alumno(personas, "Beto", familia)
    de_beto = sum(p.saldo for p in libro.pendientes_de([beto.pk]))
    adeudo = sum(p.saldo for p in libro.pendientes_de([ana.pk, beto.pk]))
    assert de_beto > 0 and adeudo > de_beto
    monto = adeudo + 50000

    cep_falso.responder("confirmado", concepto=f"COLEGIATURA {ana.matricula}")
    recibir(cliente(personas["op"]), "MBAN01002612010000601", pesos(monto))
    hecho = comprobante("MBAN01002612010000601")
    assert hecho.estado == "aplicado", (hecho.estado, hecho.motivo)
    assert hecho.titular_id == ana.pk
    movimiento = MovimientoBancario.objects.get(pk=hecho.movimiento_id)
    assert movimiento.estado == MovimientoBancario.APLICADO and movimiento.retencion == ""
    pago = Pago.objects.get()
    assert (pago.titular_id, pago.importe) == (ana.pk, monto)
    assert libro.pendientes_de([ana.pk, beto.pk]) == []
    assert Aplicacion.objects.filter(pago=pago, cargo__titular=beto).aggregate(t=Sum("importe"))["t"] == de_beto
    assert libro.remanente_de(pago) == 50000


def test_7_pendiente_sigue_el_plan_exacto_y_luego_queda_por_revisar(negocio, cep_falso, sin_temporizadores):
    from transferencias import agenda

    assert [nombre for nombre, _, _ in trabajador.TAREAS] == list(TAREAS_ANTES)
    personas = negocio
    alumno(personas, "Ana")
    fijar("transferencias_reintentos", "2,7")
    cep_falso.responder("pendiente")
    recibir(cliente(personas["op"]), "MBAN01002612010000701", "500.00")
    hecho = comprobante("MBAN01002612010000701")
    inicio = hecho.aviso_en
    assert hecho.estado == "esperando", (hecho.estado, hecho.motivo)
    assert hecho.proxima_consulta == inicio + timedelta(minutes=2)
    assert len(cep_falso.llamadas) == 1

    agenda.vencidos(inicio + timedelta(minutes=1, seconds=59))
    assert len(cep_falso.llamadas) == 1, "Consultó antes de la hora del plan"

    agenda.vencidos(inicio + timedelta(minutes=2))
    hecho.refresh_from_db()
    assert len(cep_falso.llamadas) == 2
    assert hecho.estado == "esperando" and hecho.proxima_consulta == inicio + timedelta(minutes=7)

    agenda.vencidos(inicio + timedelta(minutes=7))
    hecho.refresh_from_db()
    assert len(cep_falso.llamadas) == 3
    assert hecho.estado == "por_revisar", (hecho.estado, hecho.motivo)

    agenda.vencidos(inicio + timedelta(days=1))
    agenda.vencidos(inicio + timedelta(days=2))
    assert len(cep_falso.llamadas) == 3, "Consultó más veces que valores del plan"
    assert not Pago.objects.exists()

    for numero, invalido in enumerate(("30,5", "abc", "0", "5,30,120,240")):
        fijar("transferencias_reintentos", invalido)
        clave = f"MBAN0100261201000071{numero}"
        recibir(cliente(personas["op"]), clave, "500.00")
        otro = comprobante(clave)
        assert otro.estado == "esperando", (invalido, otro.estado)
        assert otro.proxima_consulta == otro.aviso_en + timedelta(minutes=5), invalido
    assert [nombre for nombre, _, _ in trabajador.TAREAS] == list(TAREAS_ANTES)


def test_8_ninguna_pantalla_menciona_banxico_ni_costos(negocio, cep_falso, monkeypatch):
    from mensajes import servicios as mensajes

    personas = negocio
    ana = alumno(personas, "Ana")
    d = cliente(personas["dir"])
    paginas = {}
    for clave, respuesta in {
        "MBAN01002612010000801": {"estado": "confirmado", "concepto": f"COLEGIATURA {ana.matricula}"},
        "MBAN01002612010000802": {"estado": "pendiente"},
        "MBAN01002612010000803": {"estado": "no_disponible", "motivo": "no_coincide"},
        "MBAN01002612010000804": {"estado": "no_encontrado"},
    }.items():
        cep_falso.responder(**respuesta)
        paginas[f"recepción {respuesta['estado']}"] = recibir(d, clave, "100.00", seguir=True)
    paginas["recepción sin banco"] = recibir(d, "MBAN01002612010000805", "100.00", emisor=None, seguir=True)
    paginas["lista"] = d.get(reverse("transferencias:lista"))
    paginas["configuración"] = d.get(reverse("transferencias:configuracion"))
    paginas["ficha de pago"] = d.get(reverse("titulares:ficha_pago", args=[ana.pk]))
    for nombre, estado in {
        "sin Central": {"disponible": False},
        "sin conectar": {"disponible": True, "conectado": False},
        "conectado": {"disponible": True, "conectado": True, "numero_final": "1234", "enviados_mes": 3, "paises": ["52"], "tope": 100, "tope_maximo": 1000},
    }.items():
        monkeypatch.setattr(mensajes, "estado", lambda estado=estado: dict(estado))
        paginas[f"mensajes {nombre}"] = d.get(reverse("mensajes:panel"))
    for nombre, respuesta in paginas.items():
        assert respuesta.status_code == 200, (nombre, respuesta.status_code)
        hallada = PROHIBIDAS.search(llano(respuesta.content.decode()))
        assert hallada is None, (nombre, hallada and hallada.group(0))


def foto_credito():
    return (
        sorted(Parametro.objects.filter(clave__in=("se_da_credito", "dia_semana_cobranza")).values_list("clave", "valor")),
        list(LimiteAdeudo.objects.values_list("modo_importe", "importe_maximo", "modo_dias", "dias_maximos")),
    )


@pytest.mark.django_db
def test_9_credito_en_el_asistente_y_sin_credito_no_hay_venta_a_cuenta():
    ruta = reverse("asistente:credito")
    pago = reverse("asistente:pago")
    c = Client()
    c.post(INICIO, paso_inicio(settings.TOKEN_ASISTENTE))
    antes = foto_credito()
    intruso = Client()
    assert destino(intruso.get(ruta)) == INICIO
    for datos in ({"da_credito": "no"}, {"da_credito": "si", "limite": "con_limite", "limite_importe": "1", "limite_dias": "1", "lista_adeudos": "on", "lista_dia": "2"}):
        assert destino(intruso.post(ruta, datos)) == INICIO, datos
    assert foto_credito() == antes

    con_limite = {"da_credito": "si", "limite": "con_limite", "limite_importe": "5000", "limite_dias": "60", "lista_adeudos": "on", "lista_dia": "3"}
    assert destino(c.post(ruta, con_limite)) == pago
    assert (parametro("se_da_credito"), parametro("dia_semana_cobranza")) == (1, 3)
    limite = LimiteAdeudo.actual()
    assert (limite.modo_importe, limite.importe_maximo, limite.modo_dias, limite.dias_maximos) == (VALOR, 500000, VALOR, 60)

    assert destino(c.post(ruta, {"da_credito": "no"})) == pago
    assert (parametro("se_da_credito"), parametro("dia_semana_cobranza")) == (0, 0)
    limite = LimiteAdeudo.actual()
    assert (limite.modo_importe, limite.importe_maximo, limite.modo_dias, limite.dias_maximos) == (VALOR, 500000, VALOR, 60), "«No» tocó el límite"

    Negocio.objects.filter(pk=1).update(configurado=True)
    fijar("modulo_inventario", 1)
    roles = {rol.nombre: rol for rol in Rol.objects.all()}
    op, sup = nuevo_usuario("operacion", roles["Operación"]), nuevo_usuario("supervision", roles["Supervisión"])
    ana = titular_activo(op, sup, "Ana", iniciales=())
    articulo = Articulo.objects.create(clave="CUA-1", nombre="Cuaderno", precio=5000, concepto=ConceptoCobro.objects.get(nombre="Libros"))
    vender = reverse("inventario:vender_titular", args=[ana.pk])
    ventas = cliente(op)
    previos = (Solicitud.objects.count(), Cargo.objects.filter(titular=ana).count())
    assert 'value="adeudo"' not in ventas.get(vender).content.decode()
    respuesta = ventas.post(vender, {f"cantidad_{articulo.pk}": "1", "modo": "adeudo"})
    assert respuesta.status_code < 500
    assert not Venta.objects.exists()
    assert (Solicitud.objects.count(), Cargo.objects.filter(titular=ana).count()) == previos

    fijar("se_da_credito", 1)
    ventas.post(vender, {f"cantidad_{articulo.pk}": "1", "modo": "adeudo"})
    assert list(Venta.objects.values_list("titular", "modo")) == [(ana.pk, Venta.ADEUDO)], "Con crédito la misma venta tampoco pasó: la prueba no mide el crédito"


def tarifas():
    return set(TarifaAgrupacion.objects.values_list("concepto_id", "agrupacion_id", "importe_centavos"))


def agrupaciones():
    return set(Agrupacion.objects.values_list("pk", "nombre", "activa"))


@pytest.mark.django_db
def test_10_quitar_un_grupo_con_precios_pide_confirmar_antes_de_borrarlos():
    ruta = reverse("asistente:grupos")
    conceptos = reverse("asistente:conceptos")
    c = Client()
    c.post(INICIO, paso_inicio(settings.TOKEN_ASISTENTE))
    assert destino(c.post(ruta, {"por_grupo": "si", "grupo_1": "Grupo norte", "grupo_2": "Grupo sur"})) == conceptos
    norte, sur = Agrupacion.objects.get(nombre="Grupo norte"), Agrupacion.objects.get(nombre="Grupo sur")
    concepto = ConceptoCobro.objects.order_by("pk").first()
    TarifaAgrupacion.objects.create(concepto=concepto, agrupacion=norte, importe_centavos=100000)
    TarifaAgrupacion.objects.create(concepto=concepto, agrupacion=sur, importe_centavos=120000)
    precios = tarifas()

    assert destino(c.post(ruta, {"por_grupo": "si", "grupo_1": "GRUPO NORTE", "grupo_2": "Grupo sur"})) == conceptos
    assert tarifas() == precios, "Cambiar solo mayúsculas borró precios"

    cambio = {"por_grupo": "si", "grupo_1": "GRUPO NORTE", "grupo_2": "Grupo oriente"}
    antes = (tarifas(), agrupaciones())
    respuesta = c.post(ruta, cambio)
    assert respuesta.status_code == 200, destino(respuesta)
    html = respuesta.content.decode()
    assert "Cambiar y borrar precios" in html and "No cambiar" in html
    assert (tarifas(), agrupaciones()) == antes, "Sin confirmar se guardó o se borró algo"

    assert destino(c.post(ruta, {**cambio, "confirmar_borrado": "1"})) == conceptos
    assert tarifas() == {(concepto.pk, norte.pk, 100000)}
    assert Agrupacion.objects.filter(nombre="Grupo oriente", activa=True).exists()
    assert not Agrupacion.objects.filter(pk=sur.pk, activa=True).exists()
