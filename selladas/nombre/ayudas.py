import io
import re
import socket
import urllib.request
from datetime import timedelta
from html.parser import HTMLParser
from types import SimpleNamespace

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from pruebas.conftest import cliente

# Valores del contrato 1.2.0 (fase 1, «Un solo lugar para el nombre»).
NOMBRE = "Aries"
SECUNDARIO = "logariasmoús"
ANTERIOR = "Ariasmos"
OTRO = "Zorbaxe"  # nombre inventado para comprobar que todo sale de nucleo.marca


class _Visible(HTMLParser):
    """Texto que ve la persona: sin etiquetas, atributos, <script>, <style> ni comentarios."""

    OCULTOS = {"script", "style"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self.dentro = 0

    def handle_starttag(self, etiqueta, atributos):
        if etiqueta in self.OCULTOS:
            self.dentro += 1

    def handle_endtag(self, etiqueta):
        if etiqueta in self.OCULTOS and self.dentro:
            self.dentro -= 1

    def handle_data(self, datos):
        if not self.dentro:
            self.partes.append(datos)


def texto_visible(html):
    lector = _Visible()
    lector.feed(html)
    lector.close()
    return " ".join(" ".join(lector.partes).split())


def dice(texto, nombre):
    return re.search(rf"(?<!\w){re.escape(nombre)}(?!\w)", texto, re.I) is not None


def dice_ariasmos(texto):
    return re.search(r"ariasmos", texto, re.I) is not None


def texto_pdf(contenido):
    from pypdf import PdfReader

    lector = PdfReader(io.BytesIO(contenido))
    return re.sub(r"\s+", "", "".join(p.extract_text() or "" for p in lector.pages)).upper()


# ------------------------------------------------------------ licencias


def carga_licencia(huella_instalacion, producto, ahora, dias=1):
    emitida = ahora.replace(microsecond=0) - timedelta(minutes=1)
    from nucleo.licencia import texto_de

    return {
        "formato": 1,
        "producto": producto,
        "tipo": "licencia",
        "negocio": "00000000-0000-4000-8000-000000000001",
        "instalacion": huella_instalacion,
        "plan": "base",
        "modulos": [],
        "serie": 1,
        "emitida": texto_de(emitida),
        "vence": texto_de(emitida + timedelta(days=dias)),
        "dias_gracia": 3,
    }


class Reloj:
    def __init__(self):
        self.momento = timezone.now()

    def __call__(self):
        return self.momento


def vencer_licencia(privada, monkeypatch):
    """Instala una licencia firmada con producto «ariasmos» y adelanta el reloj hasta dejarla en solo consulta."""
    from licencias import reloj, servicios

    from nucleo.licencia import firmar

    actual = Reloj()
    monkeypatch.setattr(reloj, "ahora", actual)
    documento = firmar(carga_licencia(servicios.instalacion().huella, "ariasmos", actual.momento), privada)
    assert servicios.instalar(documento).estado == "vigente"
    actual.momento += timedelta(days=30)
    assert servicios.situacion().estado == "solo_consulta"
    return actual


# ------------------------------------------------------------ escenario de páginas


def sin_red(monkeypatch):
    from actualizaciones.canales import github

    def prohibido(*args, **kwargs):
        raise AssertionError("las pruebas selladas no salen a la red")

    monkeypatch.setattr(socket.socket, "connect", prohibido)
    monkeypatch.setattr(socket, "create_connection", prohibido)
    monkeypatch.setattr(github, "abrir", prohibido)
    monkeypatch.setattr(urllib.request, "urlopen", prohibido)


def actualizacion_lista(personas, monkeypatch, settings, tmp_path):
    """Deja descargada y comprobada una versión nueva: el aviso «Lista para instalar» sale en Inicio."""
    from actualizaciones import canales, llaves, servicios

    from pruebas.actualizaciones_ayudas import (
        INSTALADA,
        CanalFalso,
        escribir_llaves,
        par,
        publicar,
    )

    uso_privada, uso = par()
    _, recuperacion = par()
    monkeypatch.setattr(llaves, "RUTA", escribir_llaves(tmp_path / "llaves-actualizacion.json", uso, recuperacion))
    settings.RUTA_ACTUALIZACIONES = str(tmp_path / "datos" / "actualizaciones")
    monkeypatch.setattr(servicios, "version_instalada", lambda: INSTALADA)
    monkeypatch.setattr(servicios, "_buscado_al_arrancar", False)
    canal = CanalFalso()
    monkeypatch.setattr(canales, "obtener", lambda *argumentos: canal)
    servicios.guardar_configuracion(True, "propietario/canal-versiones", "github" + "_pat_" + "prueba" * 6, usuario=personas["dir"])
    publicar(canal, uso_privada)
    servicios.buscar()
    servicios.pedir_descarga(personas["op"])
    servicios.ciclo()
    return settings.RUTA_ACTUALIZACIONES


def escenario(personas, privada, monkeypatch, settings, tmp_path):
    from cobros import libro
    from cobros.models import Pago, Recibo

    from pruebas.libro_ayudas import preparar_conceptos, titular_activo

    sin_red(monkeypatch)
    preparar_conceptos()
    titular = titular_activo(personas["op"], personas["sup"], "Ana")
    libro.registrar_pago(titular, 10000, Pago.BANCO, personas["dir"])
    carpeta = actualizacion_lista(personas, monkeypatch, settings, tmp_path)
    vencer_licencia(privada, monkeypatch)
    return SimpleNamespace(personas=personas, titular=titular, recibo=Recibo.objects.get(), carpeta_actualizaciones=carpeta)


def paginas(datos, **extra):
    """HTML (o texto) de cada pantalla que nombra el ataque 8, tal como lo recibe la persona."""
    direccion = cliente(datos.personas["dir"])
    resultado = {
        "entrada": cliente().get(reverse("entrar"), **extra),
        "inicio": direccion.get(reverse("inicio"), **extra),
        "recibo": direccion.get(reverse("cobros:recibo", args=[datos.recibo.pk]), **extra),
        "ficha de pago": direccion.get(reverse("titulares:ficha_pago", args=[datos.titular.pk]), **extra),
        "licencia vencida": direccion.get(reverse("licencias:estado"), **extra),
        "licencia vencida al escribir": direccion.post(reverse("usuario_nuevo"), {}, **extra),
    }
    for nombre, respuesta in resultado.items():
        esperado = 403 if nombre == "licencia vencida al escribir" else 200
        assert respuesta.status_code == esperado, (nombre, respuesta.status_code)
    contenido = {nombre: r.content.decode() for nombre, r in resultado.items()}
    assert "Lista para instalar" in contenido["inicio"], "El aviso de actualización no apareció en Inicio"
    assert resultado["licencia vencida al escribir"]["X-Ariasmos-Licencia"] == "solo-consulta"
    return contenido


def pdf_del_recibo(datos):
    respuesta = cliente(datos.personas["dir"]).get(reverse("cobros:recibo_pdf", args=[datos.recibo.pk]))
    assert respuesta.status_code == 200 and respuesta.content.startswith(b"%PDF")
    return respuesta.content


def asistente(**extra):
    """Primera pantalla del asistente en una instalación sin configurar."""
    respuesta = Client().get(reverse("asistente:inicio"), **extra)
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def visibles(contenido):
    return {nombre: texto_visible(html) for nombre, html in contenido.items()}

