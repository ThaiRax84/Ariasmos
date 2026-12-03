from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from auditoria.models import Evento
from cobros import libro
from cobros.models import ConceptoCobro
from configuracion.models import Parametro, hoy_negocio
from cuentas.models import PermisoRol, Rol
from mensajes import avisos, enlace
from mensajes.models import Aviso, Envio, PlantillaMensaje
from titulares.models import CampoContacto, Contacto, Familia
from titulares.servicios import crear_titular

from .conftest import cliente, nuevo_usuario
from .libro_ayudas import preparar_conceptos
from .test_whatsapp import _preparar, _recibo, _titular, escenario  # noqa: F401


def _parametro(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": valor})


def _aviso(dias=5, activo=True, momento="atraso"):
    aviso = Aviso.objects.get(momento=momento, dias=dias)
    aviso.activo = activo
    aviso.save()
    return aviso


def _cargo(titular, atraso=6, concepto="Libros"):
    return libro.crear_cargo(
        titular, ConceptoCobro.objects.get(nombre=concepto), 100000, hoy_negocio() - timedelta(days=atraso), "manual"
    )


def _preparar_aviso(usuario, aviso, cargo):
    return cliente(usuario).post(
        reverse("mensajes:preparar"), {"tipo": "aviso", "aviso": aviso.pk, "cargo": cargo.pk}
    )


@pytest.fixture
def sin_dias_vedados(personas):
    preparar_conceptos()
    _parametro("avisos_dias_sin_envio", "")
    return personas


def test_preparar_un_aviso_exige_que_hoy_este_en_la_lista(sin_dias_vedados):
    personas = sin_dias_vedados
    ana = _titular(personas, "Ana")
    vigente = _aviso()
    cargo = _cargo(ana)
    otro_aviso = _aviso(momento="antes", dias=3, activo=False)
    futuro = _cargo(_titular(personas, "Beto"), atraso=-20)
    pagado = _cargo(_titular(personas, "Carla"))
    libro.registrar_pago(pagado.titular, 100000, "banco", personas["op"])
    for aviso, caso in ((otro_aviso, cargo), (vigente, futuro), (vigente, pagado)):
        pagina = _preparar_aviso(personas["op"], aviso, caso)
        assert pagina.status_code == 200 and b"whatsapp://send" not in pagina.content
    assert not Envio.objects.exists()
    assert b"whatsapp://send" in _preparar_aviso(personas["op"], vigente, cargo).content
    assert Envio.objects.count() == 1


def test_el_maximo_por_semana_es_por_contacto_aunque_sean_hermanos(sin_dias_vedados):
    personas = sin_dias_vedados
    _parametro("avisos_maximo_semana", 1)
    campo = CampoContacto.objects.filter(tipo=CampoContacto.TELEFONO).first()
    familia = Familia.objects.create(nombre="Familia Doble")
    Contacto.objects.create(familia=familia, nombre="Mamá", principal=True, acepta_whatsapp=True, valores={str(campo.pk): "5512345678"})
    mayor, menor = (
        crear_titular(personas["dir"], {"nombre": nombre, "apellidos": "Doble", "familia": familia})
        for nombre in ("Mayor", "Menor")
    )
    _aviso()
    cargo_viejo = _cargo(mayor, atraso=9)
    _cargo(menor, atraso=6)
    filas = [f for f in avisos.pendientes(timezone.now()) if f["situacion"] == avisos.POR_MANDAR]
    assert len(filas) == 1 and filas[0]["cargo"].pk == cargo_viejo.pk


def test_el_cupo_descuenta_lo_ya_confirmado_y_no_repite_a_la_misma_persona(sin_dias_vedados):
    personas = sin_dias_vedados
    _parametro("avisos_maximo_semana", 2)
    ana = _titular(personas, "Ana")
    _aviso()
    _aviso(dias=15)
    _cargo(ana)
    _cargo(ana, atraso=16, concepto="Inscripción")
    web = cliente(personas["op"])
    por_mandar = [f for f in avisos.pendientes(timezone.now()) if f["situacion"] == avisos.POR_MANDAR]
    assert len(por_mandar) == 2
    web.post(reverse("mensajes:preparar"), {"tipo": "aviso", "aviso": por_mandar[0]["aviso"].pk, "cargo": por_mandar[0]["cargo"].pk})
    web.post(reverse("mensajes:confirmar", args=[Envio.objects.get().pk]))
    situaciones = sorted(f["situacion"] for f in avisos.pendientes(timezone.now()))
    assert situaciones == [avisos.ENVIADO, avisos.POR_MANDAR]
    _parametro("avisos_maximo_semana", 1)
    assert [f["situacion"] for f in avisos.pendientes(timezone.now())] == [avisos.ENVIADO]


def test_si_se_cancela_el_pago_ya_no_hay_imagen_ni_se_confirma(escenario):
    ana, recibo, personas = escenario
    _preparar(personas["op"], recibo)
    envio = Envio.objects.get()
    libro.revertir_pago(recibo.pago, "prueba", personas["dir"])
    web = cliente(personas["op"])
    assert web.get(reverse("mensajes:imagen", args=[envio.pk])).status_code == 404
    pagina = web.post(reverse("mensajes:confirmar", args=[envio.pk]))
    envio.refresh_from_db()
    assert envio.estado == Envio.SIN_ENVIAR and envio.motivo == "El pago se canceló" and envio.confirmado_en is None
    assert "El pago se canceló" in pagina.content.decode() and b"whatsapp://send" not in pagina.content
    assert not Evento.objects.filter(accion="mensaje_enviado").exists()


def test_sin_ver_titulares_no_se_prepara_ni_se_ve_ni_se_confirma(escenario):
    ana, recibo, personas = escenario
    _preparar(personas["op"], recibo)
    envio = Envio.objects.get()
    rol = Rol.objects.create(nombre="Solo mensajes", nivel=2)
    for permiso in ("enviar_whatsapp", "ver_ingresos"):
        PermisoRol.objects.create(rol=rol, permiso=permiso)
    web = cliente(nuevo_usuario("soloMensajes", rol))
    assert web.post(reverse("mensajes:preparar"), {"tipo": "recibo", "recibo": recibo.pk}).status_code == 403
    assert web.get(reverse("mensajes:imagen", args=[envio.pk])).status_code == 403
    assert web.post(reverse("mensajes:confirmar", args=[envio.pk])).status_code == 403
    assert web.post(reverse("mensajes:deshacer", args=[envio.pk])).status_code == 403
    assert web.get(reverse("mensajes:recordatorios")).status_code == 403
    envio.refresh_from_db()
    assert envio.estado == Envio.PREPARADO


def test_un_mensaje_demasiado_largo_no_se_guarda_ni_se_prepara(escenario):
    ana, recibo, personas = escenario
    panel = cliente(personas["dir"])
    campos = {"modo": "app"}
    for plantilla in PlantillaMensaje.objects.all():
        campos[f"texto_{plantilla.clave}"] = plantilla.texto
    campos["texto_recibo"] = "😀" * 900
    guardado = panel.post(reverse("mensajes:panel"), campos)
    assert guardado.status_code == 200 and "demasiado largo para abrirse en WhatsApp" in guardado.content.decode()
    assert PlantillaMensaje.objects.get(clave="recibo").texto != "😀" * 900
    PlantillaMensaje.objects.filter(clave="recibo").update(texto="Hola [nombre] " * 5)
    Contacto.objects.filter(titular=ana).update(nombre="ñ" * 150)
    pagina = _preparar(personas["op"], recibo)
    assert "demasiado largo para abrirse en WhatsApp" in pagina.content.decode()
    assert not Envio.objects.exists()


def test_el_telefono_debe_tener_de_8_a_15_digitos(escenario):
    ana, recibo, personas = escenario
    _parametro("digitos_telefono_nacional", 4)
    Contacto.objects.filter(titular=ana).update(valores={str(CampoContacto.objects.filter(tipo=CampoContacto.TELEFONO).first().pk): "5512"})
    pagina = _preparar(personas["op"], recibo)
    assert "Revisa el teléfono de Rosa" in pagina.content.decode() and b"whatsapp://send" not in pagina.content
    assert not Envio.objects.exists()
    with pytest.raises(ValueError):
        enlace.crear("5512", "hola", "app")
    _parametro("digitos_telefono_nacional", 15)
    with pytest.raises(ValueError):
        enlace.crear("+52" + "1" * 15, "hola", "web")


def test_el_recibo_muestra_asi_le_llega_y_el_menu_ofrece_recordatorios(escenario):
    ana, recibo, personas = escenario
    web = cliente(personas["op"])
    pagina = web.get(reverse("cobros:recibo", args=[recibo.pk])).content.decode()
    assert "Así le llega" in pagina and reverse("mensajes:imagen_del_recibo", args=[recibo.pk]) in pagina
    assert "Recordatorios" in pagina
    imagen = web.get(reverse("mensajes:imagen_del_recibo", args=[recibo.pk]))
    assert imagen["Content-Type"] == "image/png" and imagen["Cache-Control"] == "no-store"
    assert cliente(personas["op2"]).get(reverse("mensajes:imagen_del_recibo", args=[recibo.pk])).status_code == 403


def test_mandarme_una_prueba_nunca_usa_datos_reales_ni_crea_envios(escenario):
    ana, recibo, personas = escenario
    web = cliente(personas["dir"])
    assert "Mandarme una prueba" in web.get(reverse("mensajes:panel")).content.decode()
    con_imagen = PlantillaMensaje.objects.exclude(clave="recibo").first()
    PlantillaMensaje.objects.filter(pk=con_imagen.pk).update(imagen=b"\x89PNG", imagen_tipo="png")
    pagina = web.post(reverse("mensajes:prueba"), {"plantilla": "recibo", "telefono_prueba": "5598765432"}).content.decode()
    assert "whatsapp://send?phone=525598765432&amp;text=" in pagina
    assert "data-imagen" not in pagina
    for dato in ("Ana", "5,000.00", "7,777.00"):
        assert dato not in pagina
    assert web.get(reverse("mensajes:imagen_de_prueba", args=["recibo"])).status_code == 404
    propia = web.post(reverse("mensajes:prueba"), {"plantilla": con_imagen.clave, "telefono_prueba": "5598765432"}).content.decode()
    assert "data-imagen" in propia
    assert web.get(reverse("mensajes:imagen_de_prueba", args=[con_imagen.clave])).content == b"\x89PNG"
    malo = web.post(reverse("mensajes:prueba"), {"plantilla": "recibo", "telefono_prueba": "123"}).content.decode()
    assert "Revisa el número" in malo and "whatsapp://send" not in malo
    assert not Envio.objects.exists()
    assert cliente(personas["op"]).post(reverse("mensajes:prueba"), {"plantilla": "recibo", "telefono_prueba": "5598765432"}).status_code == 403


def _hermanos_con_un_solo_cupo(personas):
    _parametro("avisos_maximo_semana", 1)
    campo = CampoContacto.objects.filter(tipo=CampoContacto.TELEFONO).first()
    familia = Familia.objects.create(nombre="Familia Doble")
    Contacto.objects.create(familia=familia, nombre="Mamá", principal=True, acepta_whatsapp=True, valores={str(campo.pk): "5512345678"})
    mayor, menor = (
        crear_titular(personas["dir"], {"nombre": nombre, "apellidos": "Doble", "familia": familia})
        for nombre in ("Mayor", "Menor")
    )
    aviso = _aviso()
    cargo_a, cargo_b = _cargo(mayor, atraso=9), _cargo(menor, atraso=6)
    assert b"whatsapp://send" in _preparar_aviso(personas["op"], aviso, cargo_a).content
    (fila,) = avisos.pendientes(timezone.now())
    assert fila["situacion"] == avisos.POR_MANDAR and fila["preparado"]
    libro.registrar_pago(mayor, 100000, "banco", personas["op"])
    return aviso, cargo_b


def test_un_envio_preparado_aparta_su_lugar_hasta_liberarse(sin_dias_vedados):
    personas = sin_dias_vedados
    aviso, cargo_b = _hermanos_con_un_solo_cupo(personas)
    assert not [f for f in avisos.pendientes(timezone.now()) if f["situacion"] == avisos.POR_MANDAR]
    bloqueado = _preparar_aviso(personas["op"], aviso, cargo_b)
    assert b"whatsapp://send" not in bloqueado.content and Envio.objects.count() == 1
    envio = Envio.objects.get()
    cliente(personas["op"]).post(reverse("mensajes:deshacer", args=[envio.pk]))
    envio.refresh_from_db()
    assert envio.estado == Envio.SIN_ENVIAR
    assert b"whatsapp://send" in _preparar_aviso(personas["op"], aviso, cargo_b).content


def test_confirmar_marca_enviado_aunque_el_cargo_se_haya_pagado(sin_dias_vedados):
    personas = sin_dias_vedados
    _hermanos_con_un_solo_cupo(personas)
    envio = Envio.objects.get()
    cliente(personas["op"]).post(reverse("mensajes:confirmar", args=[envio.pk]))
    envio.refresh_from_db()
    assert envio.estado == Envio.ENVIADO


@pytest.mark.django_db
def test_el_menu_ofrece_recordatorios_solo_con_enviar_y_ver_titulares():
    from configuracion.contexto import menu
    from configuracion.models import vocabulario

    def textos(*permisos):
        resultado = menu(set(permisos), vocabulario(), False, "/")
        return {e["texto"] for e in resultado["visibles"] + resultado["mas"]}

    assert "Recordatorios" in textos("enviar_whatsapp", "ver_titulares")
    assert "Recordatorios" not in textos("enviar_whatsapp")
    assert "Recordatorios" not in textos("ver_titulares")
