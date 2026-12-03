"""Protecciones de selladas/avisos y selladas/mensajes_producto (fase 18b) portadas al flujo de la fase 19.

Las originales probaban el envío por Central. Aquí se prueba lo mismo con `mensajes.avisos.pendientes`,
`mensajes:preparar` y `mensajes:confirmar`. Origen de cada prueba en su nombre.
"""

import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse
from django.utils import timezone

from auditoria.models import Evento
from cobros import libro
from cobros.models import CancelacionCargo, Cargo, Prorroga
from configuracion.models import Negocio, hoy_negocio
from configuracion.moneda import formatear
from cuentas.models import PermisoRol
from mensajes import servicios, variables
from mensajes.models import Envio, PlantillaMensaje
from pruebas.conftest import cliente
from pruebas.libro_ayudas import turno_de
from selladas.whatsapp.test_whatsapp import (  # noqa: F401  gente es fixture
    aviso,
    campo,
    cargo,
    enlaces,
    filas_de,
    fijar,
    gente,
    pendientes,
    persona,
    preparar_aviso,
    preparar_recibo,
    recibo_de,
    url,
)
from titulares.models import Agrupacion, Contacto, Titular

TODOS = "Hola [nombre], [alumno] debe [concepto] por [importe] desde el [fecha], hace [dias] días. Adeudo: [adeudo]. Atentamente, [negocio]."
HOSTIL = "<script>alert('plantilla')</script>"


def titulares_en(filas):
    return {campo(f, "titular") for f in filas}


def texto_del_enlace(respuesta):
    hallados = enlaces(respuesta)
    assert hallados, "la ventana no trae enlace"
    return parse_qs(urlsplit(hallados[0]).query)["text"][0]


# ------------------------------------------------- avisos test_5


def test_avisos_5_pagado_cancelado_recargo_prorroga_baja_o_interno_no_salen_como_atraso(gente):
    aviso("atraso", 5)
    vencido = -6

    pagado = persona(gente, "Ana")
    libro.registrar_pago(pagado.titular, cargo(pagado.titular, vencido).importe_final, "banco", gente["op"])

    cancelado = persona(gente, "Beto")
    del_cancelado = cargo(cancelado.titular, vencido)
    libro.cancelar_cargo(del_cancelado, del_cancelado.importe_final, CancelacionCargo.CANCELACION, "Cancelación de prueba", gente["dir"])

    con_recargo = persona(gente, "Carla")
    base = cargo(con_recargo.titular, -40)
    libro.cancelar_cargo(base, base.importe_final, CancelacionCargo.CANCELACION, "Cancelación de prueba", gente["dir"])
    fecha = hoy_negocio() + timedelta(days=vencido)
    libro.crear_cargo(con_recargo.titular, base.concepto, 20000, fecha, Cargo.RECARGO, cargo_base=base, fecha_recargo=fecha)

    con_prorroga = persona(gente, "Diego")
    Prorroga.objects.create(cargo=cargo(con_prorroga.titular, vencido), fecha_limite=hoy_negocio() + timedelta(days=3), motivo="Prórroga de prueba", creada_por=gente["sup"])

    de_baja = persona(gente, "Elena")
    cargo(de_baja.titular, vencido)
    Titular.objects.filter(pk=de_baja.titular.pk).update(estado=Titular.BAJA)

    interno = persona(gente, "Fausto")
    cargo(interno.titular, vencido)
    Titular.todos.filter(pk=interno.titular.pk).update(interno=True)

    deudor = persona(gente, "Gabriela")
    del_deudor = cargo(deudor.titular, vencido)

    filas = pendientes()
    assert titulares_en(filas) == {deudor.titular.pk}
    assert [campo(f, "cargo") for f in filas] == [del_deudor.pk]
    assert [campo(f, "situacion") for f in filas] == ["por_mandar"]


# ------------------------------------------------- avisos test_8


def test_avisos_8_aviso_de_una_agrupacion_no_incluye_a_otra(gente):
    primero, segundo = Agrupacion.objects.create(nombre="Grupo uno"), Agrupacion.objects.create(nombre="Grupo dos")
    atrasado = aviso("atraso", 5)
    atrasado.agrupaciones.set([primero])
    gente_por_grupo = {}
    for nombre, grupo in (("Ana", primero), ("Beto", segundo), ("Carla", None)):
        alguien = persona(gente, nombre)
        Titular.objects.filter(pk=alguien.titular.pk).update(agrupacion=grupo)
        cargo(alguien.titular, -6)
        gente_por_grupo[nombre] = alguien

    filas = pendientes()
    assert titulares_en(filas) == {gente_por_grupo["Ana"].titular.pk}
    assert {campo(f, "aviso") for f in filas} == {atrasado.pk}

    respuesta = cliente(gente["dir"]).get(reverse("mensajes:recordatorios"))
    assert respuesta.status_code == 200
    pagina = respuesta.content.decode()
    assert gente_por_grupo["Ana"].titular.nombre_completo in pagina
    assert gente_por_grupo["Beto"].titular.nombre_completo not in pagina
    assert gente_por_grupo["Carla"].titular.nombre_completo not in pagina


# ------------------------------------------------- avisos test_9


def test_avisos_9_texto_con_valores_correctos_y_solo_las_variables_usadas(gente):
    PlantillaMensaje.objects.filter(clave="atraso").update(texto=TODOS)
    PlantillaMensaje.objects.filter(clave="recordatorio").update(texto="Hola [nombre], tu saldo pendiente es de [adeudo].")
    PlantillaMensaje.objects.filter(clave="sin_acceso").update(texto="Hola [nombre], tu recibo [folio] sigue pendiente.")
    atrasado = aviso("atraso", 5)
    antes = aviso("antes", 3, clave="recordatorio")
    con_folio = aviso("atraso", 15, clave="sin_acceso")

    ana = persona(gente, "Ana")
    del_ana = cargo(ana.titular, -20, importe=125000)
    Prorroga.objects.create(cargo=del_ana, fecha_limite=hoy_negocio() - timedelta(days=6), motivo="Prórroga de prueba", creada_por=gente["sup"])
    libro.registrar_pago(ana.titular, 25000, "banco", gente["op"], primero=[del_ana.pk])
    cargo(ana.titular, 20, importe=50000, concepto="Libros")

    beto = persona(gente, "Beto")
    del_beto = cargo(beto.titular, 2, importe=70000, concepto="Libros")
    cargo(beto.titular, 30, importe=10000, concepto="Libros")

    carla = persona(gente, "Carla")
    cargo(carla.titular, -16)

    filas = pendientes()
    assert {(campo(f, "titular"), campo(f, "aviso"), campo(f, "cargo")) for f in filas} == {
        (ana.titular.pk, atrasado.pk, del_ana.pk),
        (beto.titular.pk, antes.pk, del_beto.pk),
    }
    assert con_folio.pk not in {campo(f, "aviso") for f in filas}

    ok = cliente(gente["dir"])
    a_ana = texto_del_enlace(preparar_aviso(ok, atrasado, del_ana))
    esperado = {
        "nombre": "Contacto de Ana",
        "alumno": ana.titular.nombre_completo,
        "concepto": "Colegiatura",
        "importe": formatear(100000),
        "fecha": (hoy_negocio() - timedelta(days=6)).strftime("%d/%m/%Y"),
        "dias": "6",
        "adeudo": formatear(150000),
        "negocio": Negocio.actual().nombre,
    }
    assert a_ana == variables.rellenar(TODOS, esperado)

    a_beto = texto_del_enlace(preparar_aviso(ok, antes, del_beto))
    assert a_beto == f"Hola Contacto de Beto, tu saldo pendiente es de {formatear(80000)}."


# ------------------------------------------------- mensajes_producto test_8


def test_mensajes_producto_8_variable_desconocida_o_mal_formada_no_se_guarda(gente):
    plantilla = PlantillaMensaje.objects.get(clave="recordatorio")
    antes = plantilla.texto
    for texto in (
        "Hola [nombre], tu teléfono [telefono] quedó registrado.",
        "Hola [Nombre], te recordamos tu pago.",
        "Hola [nombre], {{1}} [script] te recordamos.",
        "[nombre] te recordamos tu pago pendiente.",
        "Te recordamos tu pago pendiente, [nombre]",
        "Hola [nombre][alumno], te recordamos tu pago.",
        "Hola [nombre, te recordamos tu pago.",
    ):
        try:
            servicios.guardar_plantilla(PlantillaMensaje.objects.get(pk=plantilla.pk), texto, None, False)
        except ValueError:
            pass
        assert PlantillaMensaje.objects.get(pk=plantilla.pk).texto == antes, texto
    valido = "Hola [nombre], te recordamos el pago de [concepto]."
    servicios.guardar_plantilla(PlantillaMensaje.objects.get(pk=plantilla.pk), valido, None, False)
    assert PlantillaMensaje.objects.get(pk=plantilla.pk).texto == valido

    PlantillaMensaje.objects.filter(clave="atraso").update(texto=f"Hola [nombre] {HOSTIL} vence [fecha].")
    respuesta = cliente(gente["dir"]).get(reverse("mensajes:panel"))
    assert respuesta.status_code == 200
    assert HOSTIL not in respuesta.content.decode() and "<script>alert" not in respuesta.content.decode()


# ------------------------------------------------- mensajes_producto test_7


def test_mensajes_producto_7_sin_consentimiento_permiso_o_acceso_al_recibo_no_se_prepara(gente):
    rol = gente["op"].rol
    assert "enviar_whatsapp" in rol.permisos() and "ver_ingresos" not in rol.permisos()
    propio = persona(gente, "Ana", acepta=False, iniciales=("Inscripción",))
    propio.recibo = libro.registrar_pago(propio.titular, 125000, "efectivo", gente["op"], turno=turno_de(gente["op"])).recibo
    ajeno = recibo_de(gente, "Beto")
    op = cliente(gente["op"])

    respuestas = [preparar_recibo(op, propio.recibo), preparar_recibo(op, ajeno.recibo)]
    assert respuestas[1].status_code == 403
    Contacto.objects.filter(pk=propio.contacto.pk).update(acepta_whatsapp=True)
    PermisoRol.objects.filter(rol=rol, permiso="enviar_whatsapp").delete()
    op = cliente(gente["op"])
    respuestas += [preparar_recibo(op, propio.recibo), preparar_recibo(op, ajeno.recibo)]
    assert all(r.status_code < 500 for r in respuestas)
    assert not Envio.objects.exists()
    assert reverse("mensajes:preparar") not in op.get(reverse("cobros:recibo", args=[propio.recibo.pk])).content.decode()

    PermisoRol.objects.create(rol=rol, permiso="enviar_whatsapp")
    op = cliente(gente["op"])
    assert reverse("mensajes:preparar") in op.get(reverse("cobros:recibo", args=[propio.recibo.pk])).content.decode()
    preparar_recibo(op, propio.recibo)
    envio = Envio.objects.get()
    assert (envio.recibo_id, envio.clave_envio) == (propio.recibo.pk, f"recibo-{propio.recibo.pk}-1")
    op.post(url("confirmar", envio.pk))
    bitacora = json.dumps(list(Evento.objects.filter(accion="mensaje_enviado").values_list("datos", flat=True)))
    assert Evento.objects.filter(accion="mensaje_enviado").count() == 1
    assert propio.digitos[-10:] not in bitacora

    sup = cliente(gente["sup"])
    assert preparar_recibo(sup, ajeno.recibo).status_code == 200
    assert Envio.objects.filter(recibo=ajeno.recibo).count() == 1


# ------------------------------------------------- avisos test_6 (sin horarios)


def test_avisos_6_dia_sin_envio_no_hay_recordatorios(gente):
    aviso("atraso", 5)
    ana = persona(gente, "Ana")
    cargo(ana.titular, -6)
    dia = libro.fecha_local(timezone.now()).weekday()

    fijar("avisos_dias_sin_envio", f"{(dia + 1) % 7},{dia}")
    assert pendientes() == []
    pagina = cliente(gente["dir"]).get(reverse("mensajes:recordatorios"))
    assert pagina.status_code == 200
    assert ana.titular.nombre_completo not in pagina.content.decode()

    fijar("avisos_dias_sin_envio", f"{(dia + 1) % 7}")
    assert titulares_en(pendientes()) == {ana.titular.pk}
    assert filas_de(pendientes(), ana.titular)
