"""Ayudas de las selladas de la fase 1.0.2 (correcciones de la primera prueba de usuario).

Textos exactos del contrato 1.0.2. Lo que el contrato no fija con nombre se resuelve aquí:
- La «página desde la que se envió» es la que manda el navegador en el encabezado Referer (WebView2 lo manda en todo envío);
  el producto puede además llevarla en un campo oculto o en la sesión: las pruebas solo recorren las pantallas reales.
- El token del asistente vive en el archivo de la instancia (`configuracion.json`, campo `token_asistente_hash`),
  que es donde lo deja `token-nuevo.ps1` → `manage.py inicializar --nuevo-token`.
"""
import re
from html import unescape

from django.urls import NoReverseMatch, reverse

from pruebas.test_fabrica import Campos

MENSAJE_COMA = "Escribe el importe con punto para los centavos, por ejemplo 1,500.50."
AVISO_CONFIRMADA = "Contraseña confirmada. Vuelve a presionar el botón."
BOTON_RENOVAR = "Actualizar mi licencia ahora"
RENOVADA = "Tu licencia está al día."
SIN_CONEXION = "No se pudo conectar. Revisa tu Internet e inténtalo otra vez."
SIN_ACTIVAR = "Primero activa tu licencia con tu código."
NO_SE_PUDO = "Tu licencia no se pudo actualizar. Comunícate con quien te dio el programa."
FRASE_EFECTIVO = "Se pagó en efectivo: esta colegiatura no es deducible."
SERVIDOR = "http://testserver"


def texto_plano(respuesta):
    """El texto que ve la persona: sin etiquetas y con espacios juntos."""
    html = respuesta.content.decode("utf-8", errors="replace")
    html = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def formularios(respuesta):
    lector = Campos(None)
    lector.feed(respuesta.content.decode("utf-8", errors="replace"))
    return lector.formularios


def formulario_con(respuesta, campo):
    for candidato in formularios(respuesta):
        if campo in candidato["nombres"]:
            return candidato
    raise AssertionError(f"La pantalla no tiene un formulario con {campo}")


def formulario_hacia(respuesta, accion):
    for candidato in formularios(respuesta):
        if candidato["accion"] == accion:
            return candidato
    raise AssertionError(f"La pantalla no tiene un formulario que se envíe a {accion}")


def datos_de(formulario):
    return {k: v for k, v in formulario["datos"].items() if k != "csrfmiddlewaretoken"}


def ruta_final(respuesta, inicial=None):
    """Dirección (ruta y consulta) de la última página que se abrió."""
    peticion = respuesta.request
    consulta = peticion.get("QUERY_STRING", "")
    return peticion["PATH_INFO"] + (f"?{consulta}" if consulta else "")


def ruta_renovar():
    try:
        return reverse("licencias:renovar")
    except NoReverseMatch:
        raise AssertionError("Falta la ruta licencias:renovar del contrato 1.0.2")
