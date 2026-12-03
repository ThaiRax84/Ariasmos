"""Pruebas selladas de la fase 19 (contrato-19-whatsapp.md, sección 8, ataques A1 a A8 y A10).

Se escriben antes que el código: hoy fallan o dan error de importación. Las importaciones del
producto nuevo (`mensajes.enlace`, `mensajes.avisos.pendientes`, `cobros.recibo_imagen`, rutas
`mensajes:preparar|imagen|confirmar|deshacer|recordatorios`) van dentro de las pruebas.
"""

import html
import io
import random
import re
from datetime import timedelta
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image, PngImagePlugin

from auditoria.models import Evento
from cobros import libro
from cobros.models import Cargo, ConceptoCobro
from configuracion import trabajador
from configuracion.models import Negocio, Parametro, hoy_negocio
from cuentas.models import PermisoRol, Rol
from cuentas.permisos import PERMISOS
from mensajes.models import Aviso, Envio, PlantillaMensaje
from pruebas.conftest import cliente, nuevo_usuario
from pruebas.libro_ayudas import preparar_conceptos, titular_activo
from titulares.models import CampoContacto, Contacto, Titular

# Números de relleno: no corresponden a nadie.
NACIONAL = "55 0000 01{:02d}"
PREFIJO = "52"
HOSTIL = "<script>alert(1)</script>\"><img src=x onerror=alert(2)>"
PROHIBIDAS = re.compile(r"\b(banxico|comisi[oó]n\w*|cuesta\w*|costo\w*|twilio|meta|tope\w*)\b", re.IGNORECASE)
ENLACE_APP = re.compile(r"whatsapp://send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}")
ENLACE_WEB = re.compile(r"https://web\.whatsapp\.com/send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}")
CUALQUIER_ENLACE = re.compile(r"(?:whatsapp://|https?://web\.whatsapp\.com)[^\s\"'<>]*")
TAREAS_DE_LA_18B = {
    "generar_cargos", "generar_recargos", "caducar_solicitudes", "depurar_equipos", "depurar_cargas",
    "carpeta_banco", "cifrar_secretos", "generar_cortes_mayores", "cerrar_cortes_vencidos", "lista_cobranza",
    "entregar_cortes", "respaldo", "prueba_respaldo", "verificar_bitacora", "actualizaciones", "licencia",
}
SITUACIONES = {"enviado", "por_mandar", "sin_permiso", "sin_numero"}


# ---------------------------------------------------------------- ayudas


@pytest.fixture
def gente(personas):
    preparar_conceptos()
    direccion = Rol.objects.get(nombre="Dirección")
    sin = Rol.objects.create(nombre="Todo menos WhatsApp", nivel=direccion.nivel)
    for permiso in PERMISOS:
        if permiso != "enviar_whatsapp":
            PermisoRol.objects.create(rol=sin, permiso=permiso)
    personas["sin"] = nuevo_usuario("sin_whatsapp", sin, con_totp=False)
    assert "enviar_whatsapp" in personas["dir"].rol.permisos()
    assert "administrar_mensajes" in personas["dir"].rol.permisos()
    assert not personas["sin"].tiene_permiso("enviar_whatsapp")
    fijar("avisos_dias_sin_envio", "")
    return personas


_numeros = iter(range(1, 100))


def fijar(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": valor})


def persona(gente, nombre, acepta=True, baja=False, telefono="auto", iniciales=()):
    titular = titular_activo(gente["op"], gente["sup"], nombre, iniciales=iniciales)
    numero = NACIONAL.format(next(_numeros)) if telefono == "auto" else telefono
    campo = CampoContacto.objects.get(tipo=CampoContacto.TELEFONO)
    contacto = titular.contactos.get(principal=True)
    Contacto.objects.filter(pk=contacto.pk).update(
        nombre=f"Contacto de {nombre}",
        valores={str(campo.pk): numero} if numero else {},
        acepta_whatsapp=acepta,
        baja_whatsapp=baja,
    )
    contacto.refresh_from_db()
    digitos = PREFIJO + "".join(c for c in (numero or "") if c.isdigit())
    return SimpleNamespace(titular=titular, contacto=contacto, digitos=digitos)


def recibo_de(gente, nombre, **kwargs):
    alguien = persona(gente, nombre, iniciales=("Inscripción",), **kwargs)
    pago = libro.registrar_pago(alguien.titular, 125000, "banco", gente["dir"])
    alguien.recibo = pago.recibo
    alguien.pago = pago
    return alguien


def cargo(titular, dias, importe=125000, concepto="Colegiatura"):
    vence = hoy_negocio() + timedelta(days=dias)
    return libro.crear_cargo(titular, ConceptoCobro.objects.get(nombre=concepto), importe, vence, Cargo.MANUAL, descripcion="Cargo de prueba")


def aviso(momento, dias, clave="atraso", plantilla=None):
    return Aviso.objects.create(
        momento=momento,
        dias=dias,
        plantilla=plantilla or PlantillaMensaje.objects.get(clave=clave),
        activo=True,
        activado=timezone.now() - timedelta(days=30),
    )


def preparar_recibo(c, recibo):
    return c.post(reverse("mensajes:preparar"), {"tipo": "recibo", "recibo": recibo.pk}, follow=True)


def preparar_aviso(c, un_aviso, un_cargo):
    return c.post(reverse("mensajes:preparar"), {"tipo": "aviso", "aviso": un_aviso.pk, "cargo": un_cargo.pk}, follow=True)


def url(nombre, envio_pk):
    return reverse(f"mensajes:{nombre}", args=[envio_pk])


def foto_envios():
    return sorted(Envio.objects.values_list("pk", "clave_envio", "estado", "confirmado_en", "enviado_por_id"))


def enlaces(respuesta):
    return CUALQUIER_ENLACE.findall(html.unescape(respuesta.content.decode()))


def campo(fila, nombre):
    valor = fila[nombre] if isinstance(fila, dict) else getattr(fila, nombre)
    return getattr(valor, "pk", valor)


def pendientes():
    from mensajes import avisos

    return list(avisos.pendientes(timezone.now()))


def filas_de(filas, titular):
    return [f for f in filas if campo(f, "titular") == titular.pk]


def escrituras(consultas):
    return [
        q["sql"]
        for q in consultas
        if re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE)", q["sql"], re.IGNORECASE) and "django_session" not in q["sql"]
    ]


class Formularios(HTMLParser):
    """Lee los formularios de una página para enviar el de la imagen sin fijar nombres de campos."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.formularios = []
        self._area = None
        self._select = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.formularios.append({"attrs": a, "campos": [], "archivos": [], "botones": []})
            return
        if not self.formularios:
            return
        actual = self.formularios[-1]
        if tag == "input":
            tipo = (a.get("type") or "text").lower()
            if tipo == "file":
                actual["archivos"].append(a.get("name"))
            elif tipo in ("submit", "button", "image"):
                if a.get("name"):
                    actual["botones"].append((a["name"], a.get("value", ""), a.get("value", "")))
            elif tipo in ("checkbox", "radio"):
                if "checked" in a and a.get("name"):
                    actual["campos"].append((a["name"], a.get("value", "on")))
            elif a.get("name"):
                actual["campos"].append((a["name"], a.get("value", "")))
        elif tag == "textarea" and a.get("name"):
            self._area = [a["name"], ""]
        elif tag == "select" and a.get("name"):
            self._select = [a["name"], None, None]
        elif tag == "option" and self._select is not None:
            if self._select[2] is None:
                self._select[2] = a.get("value", "")
            if "selected" in a:
                self._select[1] = a.get("value", "")
        elif tag == "button" and a.get("name") and (a.get("type") or "submit").lower() == "submit":
            actual["botones"].append((a["name"], a.get("value", ""), ""))

    def handle_data(self, data):
        if self._area is not None:
            self._area[1] += data
        if self.formularios and self.formularios[-1]["botones"] and self.formularios[-1]["botones"][-1][2] == "":
            nombre, valor, _ = self.formularios[-1]["botones"][-1]
            if data.strip():
                self.formularios[-1]["botones"][-1] = (nombre, valor, data.strip())

    def handle_endtag(self, tag):
        if tag == "textarea" and self._area is not None:
            nombre, valor = self._area
            if valor.startswith("\r\n"):
                valor = valor[2:]
            elif valor.startswith("\n"):
                valor = valor[1:]
            self.formularios[-1]["campos"].append((nombre, valor))
            self._area = None
        elif tag == "select" and self._select is not None:
            nombre, elegido, primero = self._select
            self.formularios[-1]["campos"].append((nombre, elegido if elegido is not None else primero or ""))
            self._select = None


def formulario_de_imagen(pagina, ruta_panel):
    lector = Formularios()
    lector.feed(pagina)
    con_archivo = [f for f in lector.formularios if f["archivos"]]
    assert con_archivo, "el panel no ofrece subir imagen de plantilla (sección 6)"
    preferido = [f for f in con_archivo if "atraso" in f["attrs"].get("action", "") or any(v == "atraso" for _, v in f["campos"])]
    elegido = (preferido or con_archivo)[0]
    datos = {}
    for nombre, valor in elegido["campos"]:
        datos.setdefault(nombre, valor)
    subir = [b for b in elegido["botones"] if re.search(r"subir|guardar|imagen", f"{b[1]} {b[2]}", re.IGNORECASE)]
    if subir:
        datos[subir[0][0]] = subir[0][1]
    accion = elegido["attrs"].get("action") or ruta_panel
    return html.unescape(accion), elegido["archivos"][0], datos


def subir_imagen(c, nombre_archivo, contenido, tipo="image/png"):
    ruta = reverse("mensajes:panel")
    pagina = c.get(ruta)
    assert pagina.status_code == 200
    accion, campo_archivo, datos = formulario_de_imagen(pagina.content.decode(), ruta)
    datos[campo_archivo] = SimpleUploadedFile(nombre_archivo, contenido, content_type=tipo)
    respuesta = c.post(accion, datos)
    assert respuesta.status_code < 500
    return respuesta


def foto_imagenes():
    return sorted((p.pk, bytes(p.imagen) if p.imagen is not None else None, p.imagen_tipo, p.texto) for p in PlantillaMensaje.objects.all())


class TextoVisible(HTMLParser):
    VISIBLES = ("title", "alt", "aria-label", "placeholder")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self._oculto = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._oculto += 1
        a = dict(attrs)
        self.partes += [a[n] for n in self.VISIBLES if a.get(n)]
        if tag == "input" and (a.get("type") or "").lower() in ("submit", "button") and a.get("value"):
            self.partes.append(a["value"])

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._oculto:
            self._oculto -= 1

    def handle_data(self, data):
        if not self._oculto:
            self.partes.append(data)


def palabras_prohibidas(respuesta):
    lector = TextoVisible()
    lector.feed(respuesta.content.decode())
    return sorted({m.group(0) for m in PROHIBIDAS.finditer(" ".join(lector.partes))})


def png(ancho=40, alto=30, texto=None):
    imagen = Image.new("RGB", (ancho, alto), (30, 120, 200))
    salida = io.BytesIO()
    info = None
    if texto:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", texto)
    imagen.save(salida, "PNG", pnginfo=info)
    return salida.getvalue()


def jpeg_con_exif(marca):
    imagen = Image.new("RGB", (64, 48), (200, 80, 40))
    exif = Image.Exif()
    exif[0x010E] = marca  # ImageDescription
    exif[0x013B] = marca  # Artist
    salida = io.BytesIO()
    imagen.save(salida, "JPEG", exif=exif.tobytes(), comment=marca.encode())
    return salida.getvalue()


def png_pesado():
    azar = random.Random(19)
    imagen = Image.frombytes("RGB", (1000, 1000), azar.randbytes(3_000_000))
    salida = io.BytesIO()
    imagen.save(salida, "PNG")
    contenido = salida.getvalue()
    assert len(contenido) > 1_500_000
    return contenido


def tipo_real(contenido):
    if contenido.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if contenido.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


# ---------------------------------------------------------------- A1


def test_a1_sin_enviar_whatsapp_todo_403_y_la_imagen_no_sale_sin_sesion_ni_equipo(gente):
    ana = recibo_de(gente, "Ana")
    ok = cliente(gente["dir"])
    assert preparar_recibo(ok, ana.recibo).status_code == 200
    envio = Envio.objects.get(recibo=ana.recibo)
    beto = persona(gente, "Beto")
    atraso = aviso("atraso", 5)
    adeudo = cargo(beto.titular, -6)
    carla = recibo_de(gente, "Carla")
    antes = foto_envios()

    sin = cliente(gente["sin"])
    assert sin.post(reverse("mensajes:preparar"), {"tipo": "recibo", "recibo": carla.recibo.pk}).status_code == 403
    assert sin.post(reverse("mensajes:preparar"), {"tipo": "aviso", "aviso": atraso.pk, "cargo": adeudo.pk}).status_code == 403
    assert sin.get(url("imagen", envio.pk)).status_code == 403
    assert sin.post(url("confirmar", envio.pk)).status_code == 403
    assert foto_envios() == antes
    Envio.objects.filter(pk=envio.pk).update(estado="enviado", confirmado_en=timezone.now(), enviado_por=gente["dir"])
    antes = foto_envios()
    assert sin.post(url("deshacer", envio.pk)).status_code == 403
    assert sin.get(reverse("mensajes:recordatorios")).status_code == 403
    assert foto_envios() == antes

    for intruso in (cliente(None), cliente(gente["dir"], credencial="equipo-no-aprobado-19")):
        respuesta = intruso.get(url("imagen", envio.pk))
        assert respuesta.status_code != 200
        assert not respuesta.get("Content-Type", "").startswith("image/")
        assert b"\x89PNG" not in respuesta.content and b"\xff\xd8\xff" not in respuesta.content

    servida = ok.get(url("imagen", envio.pk))
    assert servida.status_code == 200 and tipo_real(servida.content) == "image/png"


# ---------------------------------------------------------------- A2


def test_a2_sin_consentimiento_con_baja_o_sin_telefono_valido_no_hay_envio_ni_enlace(gente):
    ok = cliente(gente["dir"])
    casos = {
        "no acepta": recibo_de(gente, "Dana", acepta=False),
        "pidió baja": recibo_de(gente, "Elsa", baja=True),
        "sin teléfono": recibo_de(gente, "Fito", telefono=""),
        "teléfono inválido": recibo_de(gente, "Gael", telefono="55 0000"),
        "teléfono con letras": recibo_de(gente, "Hugo", telefono="55 0000 01AB"),
    }
    sin_numero = persona(gente, "Iris", telefono="")
    atraso = aviso("atraso", 5)
    adeudo = cargo(sin_numero.titular, -6)
    for caso, alguien in casos.items():
        respuesta = preparar_recibo(ok, alguien.recibo)
        assert respuesta.status_code < 500, caso
        assert not Envio.objects.filter(recibo=alguien.recibo).exists(), caso
        assert enlaces(respuesta) == [], caso
    respuesta = preparar_aviso(ok, atraso, adeudo)
    assert respuesta.status_code < 500
    assert not Envio.objects.filter(cargo=adeudo).exists()
    assert enlaces(respuesta) == []
    assert Envio.objects.count() == 0


# ---------------------------------------------------------------- A3


def test_a3_el_enlace_solo_lleva_digitos_y_el_texto_no_crea_parametros(gente):
    from mensajes import enlace

    texto = 'Hola & adiós #folio=12 ?x=1\nsegunda línea "comillas" \'simples\' 😀 %41 +más'
    for modo, esquema, host, ruta, patron in (
        ("app", "whatsapp", "send", "", ENLACE_APP),
        ("web", "https", "web.whatsapp.com", "/send", ENLACE_WEB),
    ):
        for telefono in ("55 0000 0142", "+52 (55) 0000-0142", "525500000142"):
            creado = enlace.crear(telefono, texto, modo)
            assert patron.fullmatch(creado), (modo, creado)
            partes = urlsplit(creado)
            assert (partes.scheme, partes.netloc, partes.path, partes.fragment) == (esquema, host, ruta, "")
            assert partes.username is None and partes.password is None
            consulta = parse_qs(partes.query, keep_blank_values=True, strict_parsing=True)
            assert set(consulta) == {"phone", "text"}
            assert consulta["phone"] == ["525500000142"]
            assert consulta["text"] == [texto]
            assert unquote(creado.split("&text=", 1)[1]) == texto
    for invalido in ("", "55 0000", "55 0000 01AB", "javascript:alert(1)", "55 0000 0142&text=x", "1" * 40):
        for modo in ("app", "web"):
            try:
                creado = enlace.crear(invalido, texto, modo)
            except ValueError:
                continue
            assert not creado, (invalido, modo, creado)

    ok = cliente(gente["dir"])
    ana = recibo_de(gente, "Ana")
    for modo, patron in (("app", ENLACE_APP), ("web", ENLACE_WEB)):
        fijar("whatsapp_modo", modo)
        respuesta = preparar_recibo(ok, ana.recibo)
        assert respuesta.status_code == 200
        hallados = enlaces(respuesta)
        assert hallados, f"la ventana no trae el enlace «No se abrió WhatsApp» en modo {modo}"
        for hallado in hallados:
            assert patron.fullmatch(hallado), hallado
            assert parse_qs(urlsplit(hallado).query)["phone"] == [ana.digitos]


# ---------------------------------------------------------------- A4


def test_a4_nombre_o_concepto_hostil_sale_escapado_en_la_ventana(gente):
    ok = cliente(gente["dir"])
    ana = recibo_de(gente, "Ana")
    Titular.objects.filter(pk=ana.titular.pk).update(nombre=HOSTIL)
    Contacto.objects.filter(pk=ana.contacto.pk).update(nombre=HOSTIL)
    ConceptoCobro.objects.filter(nombre="Colegiatura").update(nombre=HOSTIL)
    PlantillaMensaje.objects.filter(clave="recibo").update(texto="Hola [nombre], recibo de [alumno].")
    PlantillaMensaje.objects.filter(clave="atraso").update(texto="Hola [nombre], [alumno] debe [concepto].")
    beto = persona(gente, "Beto")
    Contacto.objects.filter(pk=beto.contacto.pk).update(nombre=HOSTIL)
    atraso = aviso("atraso", 5)
    adeudo = cargo(beto.titular, -6, concepto=HOSTIL)

    respuestas = [preparar_recibo(ok, ana.recibo), preparar_aviso(ok, atraso, adeudo)]
    for envio in Envio.objects.all():
        ok.post(url("confirmar", envio.pk))
        respuestas.append(ok.post(url("confirmar", envio.pk), follow=True))
    respuestas.append(ok.get(reverse("mensajes:recordatorios")))
    assert Envio.objects.count() == 2
    for respuesta in respuestas:
        assert respuesta.status_code < 400
        crudo = respuesta.content.decode()
        assert "<script>alert(1)" not in crudo
        assert "<img src=x onerror" not in crudo
        assert '"><img src=x' not in crudo


# ---------------------------------------------------------------- A5


def test_a5_preparar_y_confirmar_son_idempotentes_y_deshacer_regresa(gente):
    ok = cliente(gente["dir"])
    otro = cliente(gente["sup"])
    ana = recibo_de(gente, "Ana")
    assert preparar_recibo(ok, ana.recibo).status_code == 200
    assert preparar_recibo(ok, ana.recibo).status_code == 200
    assert Envio.objects.filter(recibo=ana.recibo).count() == 1
    envio = Envio.objects.get(recibo=ana.recibo)
    assert envio.estado == "preparado" and envio.confirmado_en is None

    assert ok.post(url("confirmar", envio.pk)).status_code < 400
    envio.refresh_from_db()
    assert envio.estado == "enviado" and envio.confirmado_en is not None and envio.enviado_por_id == gente["dir"].pk
    primera = foto_envios()
    assert otro.post(url("confirmar", envio.pk)).status_code < 500
    assert foto_envios() == primera
    assert Evento.objects.filter(accion="mensaje_enviado").count() == 1

    assert ok.post(url("deshacer", envio.pk)).status_code < 400
    envio.refresh_from_db()
    assert envio.estado == "sin_enviar"
    assert Envio.objects.count() == 1

    beto = persona(gente, "Beto")
    atraso = aviso("atraso", 5)
    adeudo = cargo(beto.titular, -6)
    preparar_aviso(ok, atraso, adeudo)
    preparar_aviso(ok, atraso, adeudo)
    assert Envio.objects.filter(aviso=atraso, cargo=adeudo).count() == 1
    assert Envio.objects.count() == 2


def test_a5_inexistente_da_404_y_recibo_revertido_no_se_prepara(gente):
    ok = cliente(gente["dir"])
    ana = recibo_de(gente, "Ana")
    libro.revertir_pago(ana.pago, "Pago capturado por error", gente["dir"])
    respuesta = preparar_recibo(ok, ana.recibo)
    assert respuesta.status_code < 500
    assert not Envio.objects.filter(recibo=ana.recibo).exists()
    assert enlaces(respuesta) == []

    beto = recibo_de(gente, "Beto")
    preparar_recibo(ok, beto.recibo)
    envio = Envio.objects.get(recibo=beto.recibo)
    falso = envio.pk + 1000
    antes = foto_envios()
    assert ok.post(url("confirmar", falso)).status_code == 404
    assert ok.post(url("deshacer", falso)).status_code == 404
    assert ok.get(url("imagen", falso)).status_code == 404
    assert foto_envios() == antes
    assert not Evento.objects.filter(accion="mensaje_enviado").exists()


# ---------------------------------------------------------------- A6


def test_a6_recordatorios_sin_duplicados_y_enviado_tras_confirmar(gente):
    ok = cliente(gente["dir"])
    atraso = aviso("atraso", 5)
    dos = persona(gente, "Ana")
    cargo(dos.titular, -6)
    cargo(dos.titular, -8)
    uno = persona(gente, "Beto")
    suyo = cargo(uno.titular, -6)
    sin_permiso = persona(gente, "Carla", acepta=False)
    cargo(sin_permiso.titular, -6)
    sin_numero = persona(gente, "Dana", telefono="")
    cargo(sin_numero.titular, -6)

    filas = pendientes()
    assert all(campo(f, "situacion") in SITUACIONES for f in filas)
    assert len(filas_de(filas, dos.titular)) == 1
    assert [campo(f, "situacion") for f in filas_de(filas, uno.titular)] == ["por_mandar"]
    assert [campo(f, "situacion") for f in filas_de(filas, sin_permiso.titular)] == ["sin_permiso"]
    assert [campo(f, "situacion") for f in filas_de(filas, sin_numero.titular)] == ["sin_numero"]
    assert [campo(f, "contacto") for f in filas_de(filas, uno.titular)] == [uno.contacto.pk]

    preparar_aviso(ok, atraso, suyo)
    envio = Envio.objects.get(aviso=atraso, cargo=suyo)
    assert [campo(f, "situacion") for f in filas_de(pendientes(), uno.titular)] == ["por_mandar"]
    ok.post(url("confirmar", envio.pk))
    filas = pendientes()
    assert [campo(f, "situacion") for f in filas_de(filas, uno.titular)] == ["enviado"]
    assert len(filas_de(filas, dos.titular)) == 1
    assert ok.get(reverse("mensajes:recordatorios")).status_code == 200


def test_a6_maximo_por_semana_y_abrir_la_pantalla_no_escribe(gente, sin_central_ni_red):
    ok = cliente(gente["dir"])
    fijar("avisos_maximo_semana", "1")
    antes = aviso("antes", 3, clave="recordatorio")
    atraso = aviso("atraso", 5)
    ana = persona(gente, "Ana")
    proximo = cargo(ana.titular, 2)
    vencido = cargo(ana.titular, -6)
    beto = persona(gente, "Beto")
    cargo(beto.titular, -6)

    preparar_aviso(ok, atraso, vencido)
    ok.post(url("confirmar", Envio.objects.get(aviso=atraso, cargo=vencido).pk))
    filas = filas_de(pendientes(), ana.titular)
    assert [campo(f, "situacion") for f in filas].count("enviado") == 1
    assert "por_mandar" not in [campo(f, "situacion") for f in filas], "se pasó del máximo de avisos por semana"
    assert Envio.objects.filter(aviso=antes, cargo=proximo).count() == 0

    fotos = (foto_envios(), Evento.objects.count(), list(Aviso.objects.values_list("pk", "activo", "activado")))
    with CaptureQueriesContext(connection) as consultas:
        pendientes()
        respuesta = ok.get(reverse("mensajes:recordatorios"))
    assert respuesta.status_code == 200
    assert escrituras(consultas.captured_queries) == []
    assert fotos == (foto_envios(), Evento.objects.count(), list(Aviso.objects.values_list("pk", "activo", "activado")))
    assert sin_central_ni_red.llamadas == []


# ---------------------------------------------------------------- A7


def test_a7_el_trabajador_no_tiene_tareas_de_mensajes_ni_nuevas():
    nombres = [tarea[0] for tarea in trabajador.TAREAS]
    assert "mensajes" not in nombres and "avisos" not in nombres
    assert set(nombres) <= TAREAS_DE_LA_18B
    assert not hasattr(trabajador, "_mensajes") and not hasattr(trabajador, "_avisos")


# ---------------------------------------------------------------- A8


def test_a8_archivos_que_no_son_imagen_o_pesados_se_rechazan_sin_guardar(gente):
    ok = cliente(gente["dir"])
    antes = foto_imagenes()
    malos = [
        ("notas.png", b"esto no es una imagen\n" * 20, "image/png"),
        ("logo.png", b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/png"),
        ("pagina.png", b"<!DOCTYPE html><html><body><script>alert(1)</script></body></html>", "image/png"),
        ("cortada.png", png()[:40], "image/png"),
        ("pesada.png", png_pesado(), "image/png"),
    ]
    for nombre, contenido, tipo in malos:
        subir_imagen(ok, nombre, contenido, tipo)
        assert foto_imagenes() == antes, nombre


def test_a8_imagen_valida_se_guarda_sin_metadatos_y_se_sirve_con_su_tipo_y_nosniff(gente):
    ok = cliente(gente["dir"])
    for nombre, contenido, tipo, marca in (
        ("con_texto.png", png(texto="MARCA-PNG-19"), "image/png", b"MARCA-PNG-19"),
        ("foto.png", jpeg_con_exif("MARCA-EXIF-19"), "image/png", b"MARCA-EXIF-19"),
    ):
        subir_imagen(ok, nombre, contenido, tipo)
        con_imagen = PlantillaMensaje.objects.exclude(imagen=None)
        assert con_imagen.count() == 1, nombre
        plantilla = con_imagen.get()
        guardada = bytes(plantilla.imagen)
        assert marca not in guardada and b"Exif" not in guardada
        abierta = Image.open(io.BytesIO(guardada))
        assert abierta.format in ("PNG", "JPEG")
        assert plantilla.imagen_tipo == abierta.format.lower()
        assert tipo_real(guardada) == f"image/{plantilla.imagen_tipo}"
        assert not abierta.getexif() and not {"exif", "comment", "Comment", "xmp", "icc_profile"} & set(abierta.info)
        assert max(abierta.size) <= 2000 and len(guardada) <= 1_500_000

    assert plantilla.clave != "recibo"
    beto = persona(gente, "Beto")
    un_aviso = aviso("atraso", 5, plantilla=plantilla)
    adeudo = cargo(beto.titular, -6)
    preparar_aviso(ok, un_aviso, adeudo)
    envio = Envio.objects.get(aviso=un_aviso, cargo=adeudo)
    servida = ok.get(url("imagen", envio.pk))
    assert servida.status_code == 200
    contenido = b"".join(servida.streaming_content) if servida.streaming else servida.content
    assert servida["Content-Type"].split(";")[0].strip() == tipo_real(contenido) == f"image/{plantilla.imagen_tipo}"
    assert servida["X-Content-Type-Options"] == "nosniff"
    assert "no-store" in servida["Cache-Control"]

    sin_imagen = persona(gente, "Carla")
    solo_texto = aviso("antes", 3, clave="recordatorio")
    PlantillaMensaje.objects.filter(clave="recordatorio").update(imagen=None, imagen_tipo="")
    proximo = cargo(sin_imagen.titular, 2)
    preparar_aviso(ok, solo_texto, proximo)
    envio = Envio.objects.get(aviso=solo_texto, cargo=proximo)
    assert ok.get(url("imagen", envio.pk)).status_code == 404


# ---------------------------------------------------------------- A10


def test_a10_ninguna_pantalla_menciona_costos_ni_proveedores(gente):
    ok = cliente(gente["dir"])
    ana = recibo_de(gente, "Ana")
    beto = persona(gente, "Beto")
    aviso("atraso", 5)
    cargo(beto.titular, -6)
    pantallas = {
        "panel": ok.get(reverse("mensajes:panel")),
        "recordatorios": ok.get(reverse("mensajes:recordatorios")),
        "ventana": preparar_recibo(ok, ana.recibo),
        "recibo": ok.get(reverse("cobros:recibo", args=[ana.recibo.pk])),
    }
    for nombre, respuesta in pantallas.items():
        assert respuesta.status_code == 200, nombre
        assert palabras_prohibidas(respuesta) == [], nombre


def test_a10_la_imagen_del_recibo_es_un_png_hecho_del_pdf(gente, monkeypatch):
    from cobros import recibo_pdf

    ana = recibo_de(gente, "Ana")
    original = recibo_pdf.generar
    llamadas = []

    def espia(objeto, negocio):
        llamadas.append(objeto.pk)
        return original(objeto, negocio)

    monkeypatch.setattr(recibo_pdf, "generar", espia)
    from cobros import recibo_imagen

    for nombre, valor in list(vars(recibo_imagen).items()):
        if valor is original:
            monkeypatch.setattr(recibo_imagen, nombre, espia)
    contenido = recibo_imagen.generar(ana.recibo, Negocio.actual())
    assert llamadas == [ana.recibo.pk]
    assert isinstance(contenido, bytes) and contenido.startswith(b"\x89PNG\r\n\x1a\n")
    imagen = Image.open(io.BytesIO(contenido))
    assert imagen.format == "PNG"
    imagen.verify()
