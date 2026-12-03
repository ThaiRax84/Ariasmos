import io
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from auditoria.models import Evento
from cobros import libro, recibo_imagen
from cobros.models import ConceptoCobro, Pago
from configuracion import trabajador
from mensajes import avisos, enlace, variables
from mensajes.models import Aviso, Envio, PlantillaMensaje
from titulares.models import CampoContacto, Contacto
from titulares.servicios import crear_titular

from .conftest import cliente
from .libro_ayudas import preparar_conceptos

PALABRAS_PROHIBIDAS = ("Banxico", "comisión", "cuesta", "costo", "Twilio", "Meta", "tope")


def _titular(personas, nombre, telefono="5512345678", acepta=True):
    campo = CampoContacto.objects.filter(tipo=CampoContacto.TELEFONO).first()
    valores = {str(campo.pk): telefono} if telefono else {}
    titular = crear_titular(
        personas["dir"],
        {"nombre": nombre, "apellidos": "Prueba"},
        contacto={"nombre": "Rosa", "valores": valores},
    )
    Contacto.objects.filter(titular=titular).update(acepta_whatsapp=acepta)
    return titular


def _recibo(personas, titular):
    libro.crear_cargo(
        titular, ConceptoCobro.objects.get(nombre="Inscripción"), 777700, timezone.now().date(), "manual"
    )
    return libro.registrar_pago(titular, 500000, Pago.BANCO, personas["op"]).recibo


def _png(lado=40):
    destino = io.BytesIO()
    Image.new("RGB", (lado, lado), "white").save(destino, "PNG")
    return destino.getvalue()


@pytest.fixture
def escenario(personas):
    preparar_conceptos()
    ana = _titular(personas, "Ana")
    return ana, _recibo(personas, ana), personas


def _preparar(usuario, recibo, **cabeceras):
    return cliente(usuario).post(
        reverse("mensajes:preparar"), {"tipo": "recibo", "recibo": recibo.pk}, **cabeceras
    )


def test_preparar_el_recibo_da_el_enlace_la_imagen_y_es_idempotente(escenario):
    ana, recibo, personas = escenario
    pagina = _preparar(personas["op"], recibo)
    assert pagina.status_code == 200
    texto = pagina.content.decode()
    assert "whatsapp://send?phone=525512345678&amp;text=" in texto
    assert "style=" not in texto and "<script>" not in texto
    for palabra in PALABRAS_PROHIBIDAS:
        assert palabra not in texto
    _preparar(personas["op"], recibo)
    (envio,) = Envio.objects.all()
    imagen = cliente(personas["op"]).get(reverse("mensajes:imagen", args=[envio.pk]))
    assert imagen["Content-Type"] == "image/png" and imagen.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert imagen["Cache-Control"] == "no-store"
    assert cliente(personas["op2"]).get(reverse("mensajes:imagen", args=[envio.pk])).status_code == 403


def test_confirmar_y_deshacer_cambian_el_estado_una_sola_vez_y_dejan_bitacora(escenario):
    ana, recibo, personas = escenario
    _preparar(personas["op"], recibo)
    envio = Envio.objects.get()
    web = cliente(personas["op"])
    for _ in range(2):
        web.post(reverse("mensajes:confirmar", args=[envio.pk]))
    envio.refresh_from_db()
    assert envio.estado == Envio.ENVIADO and envio.confirmado_en and envio.enviado_por == personas["op"]
    assert Evento.objects.filter(accion="mensaje_enviado").count() == 1
    for _ in range(2):
        web.post(reverse("mensajes:deshacer", args=[envio.pk]))
    envio.refresh_from_db()
    assert envio.estado == Envio.SIN_ENVIAR and envio.confirmado_en is None
    assert Evento.objects.filter(accion="mensaje_deshecho").count() == 1
    assert cliente(personas["op2"]).post(reverse("mensajes:confirmar", args=[envio.pk])).status_code == 403


def test_sin_permiso_de_la_persona_sin_numero_o_con_recibo_revertido_no_se_prepara(personas):
    preparar_conceptos()
    sin_permiso = _titular(personas, "Beto", acepta=False)
    sin_numero = _titular(personas, "Carla", telefono="")
    revertido = _titular(personas, "Dino")
    recibos = [_recibo(personas, t) for t in (sin_permiso, sin_numero, revertido)]
    libro.revertir_pago(recibos[2].pago, "prueba", personas["dir"])
    for recibo in recibos:
        pagina = _preparar(personas["op"], recibo)
        assert pagina.status_code == 200 and b"whatsapp://send" not in pagina.content
    assert not Envio.objects.exists()


@pytest.mark.django_db
def test_el_enlace_escapa_el_texto_y_respeta_el_modo():
    app = enlace.crear("55 1234 5678", "Hola & adiós #1 ñ\n100%", "app")
    assert app == "whatsapp://send?phone=525512345678&text=Hola%20%26%20adi%C3%B3s%20%231%20%C3%B1%0A100%25"
    assert enlace.crear("5512345678", "x", "web").startswith("https://web.whatsapp.com/send?phone=")
    for malo in (("5512345678", "x", "otro"), ("12", "x", "app"), ("5512345678", "a" * 5000, "app")):
        with pytest.raises(ValueError):
            enlace.crear(*malo)


def test_el_fragmento_no_trae_pagina_completa_y_sin_js_si(escenario):
    ana, recibo, personas = escenario
    fragmento = _preparar(personas["op"], recibo, HTTP_X_ARIASMOS_FRAGMENTO="1").content.decode()
    completa = _preparar(personas["op"], recibo).content.decode()
    assert "<html" not in fragmento and "<html" in completa
    assert 'method="post"' in completa and "details" in completa


def _lunes_a_las_diez():
    dia = date(2026, 11, 30)
    return datetime.combine(dia, time(10), ZoneInfo("America/Mexico_City")), dia


def test_recordatorios_se_calculan_al_abrir_sin_escribir_y_respetan_el_maximo(personas, monkeypatch):
    preparar_conceptos()
    ahora, hoy = _lunes_a_las_diez()
    monkeypatch.setattr("mensajes.views.timezone", SimpleNamespace(now=lambda: ahora))
    aviso = Aviso.objects.get(momento="atraso", dias=5)
    aviso.activo = True
    aviso.save()
    ana = _titular(personas, "Ana")
    cargo = libro.crear_cargo(ana, ConceptoCobro.objects.get(nombre="Libros"), 100000, hoy - timedelta(days=6), "manual")
    _titular(personas, "Beto", acepta=False)
    antes = Envio.objects.count(), Evento.objects.count()
    (fila,) = avisos.pendientes(ahora)
    assert (Envio.objects.count(), Evento.objects.count()) == antes
    assert fila["cargo"].pk == cargo.pk and fila["situacion"] == avisos.POR_MANDAR
    respuesta = cliente(personas["op"]).post(
        reverse("mensajes:preparar"), {"tipo": "aviso", "aviso": aviso.pk, "cargo": cargo.pk}
    )
    assert b"whatsapp://send" in respuesta.content
    envio = Envio.objects.get()
    cliente(personas["op"]).post(reverse("mensajes:confirmar", args=[envio.pk]))
    (fila,) = avisos.pendientes(ahora)
    assert fila["situacion"] == avisos.ENVIADO
    assert cliente(personas["op"]).get(reverse("mensajes:recordatorios")).status_code == 200
    assert not {"mensajes", "avisos"} & {nombre for nombre, *_ in trabajador.TAREAS}


def test_el_panel_valida_la_imagen_y_la_guarda_ya_reducida(personas):
    preparar_conceptos()
    atraso = PlantillaMensaje.objects.exclude(clave="recibo").first()
    web = cliente(personas["dir"])
    base = {"modo": "web"}
    for plantilla in PlantillaMensaje.objects.all():
        base[f"texto_{plantilla.clave}"] = variables.para_mostrar(plantilla.texto)
    malo = web.post(reverse("mensajes:panel"), {**base, f"imagen_{atraso.clave}": SimpleUploadedFile("x.png", b"no soy imagen")})
    assert malo.status_code == 200
    bueno = web.post(reverse("mensajes:panel"), {**base, f"imagen_{atraso.clave}": SimpleUploadedFile("x.png", _png(3000))})
    assert bueno.status_code == 302
    atraso.refresh_from_db()
    assert atraso.imagen_tipo == "png" and max(Image.open(io.BytesIO(atraso.imagen)).size) <= 2000
    assert cliente(personas["op"]).get(reverse("mensajes:panel")).status_code == 403


def test_la_imagen_del_recibo_es_un_png_recortado_del_pdf(escenario):
    from configuracion.models import Negocio

    ana, recibo, personas = escenario
    contenido = recibo_imagen.generar(recibo, Negocio.objects.first())
    imagen = Image.open(io.BytesIO(contenido))
    assert imagen.format == "PNG" and 200 < imagen.width < 2500 and imagen.height > 200
