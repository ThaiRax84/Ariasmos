"""Ataque 7 del contrato 1.0.2: «Actualizar mi licencia ahora» (`licencias:renovar`).

`licencias.servicios.renovar()` se sustituye por un doble que cuenta las llamadas y devuelve el resultado de cada caso:
ninguna prueba habla con Central. La licencia se instala firmada con la llave de prueba de las selladas de licencia.
"""
import pytest
from django.test import Client
from django.urls import reverse

from licencias import servicios
from licencias.models import Instalacion
from pruebas.conftest import cliente
from selladas.cupo_equipos.ayudas import instalar

from .ayudas import BOTON_RENOVAR, NO_SE_PUDO, RENOVADA, SIN_ACTIVAR, SIN_CONEXION, formularios, ruta_renovar, texto_plano

pytestmark = pytest.mark.django_db
RESULTADOS = {
    "renovada": RENOVADA,
    "sin_conexion": SIN_CONEXION,
    "apagada": SIN_ACTIVAR,
    "pago_pendiente": NO_SE_PUDO,
    "revocada": NO_SE_PUDO,
    "rechazada": NO_SE_PUDO,
}
TODOS = (RENOVADA, SIN_CONEXION, SIN_ACTIVAR, NO_SE_PUDO)


class Doble:
    def __init__(self, resultado):
        self.resultado = resultado
        self.llamadas = 0

    def __call__(self, *args, **kwargs):
        self.llamadas += 1
        return self.resultado


@pytest.fixture
def activada(personas, central):
    instalar(central, [])
    Instalacion.objects.filter(pk=1).update(activada=True)
    return personas


def _doble(monkeypatch, resultado):
    doble = Doble(resultado)
    monkeypatch.setattr(servicios, "renovar", doble)
    return doble


def _sin_textos_de_pago(texto):
    bajo = texto.lower()
    for palabra in ("pago pendiente", "pago_pendiente", "costo", "adeudo de la licencia"):
        assert palabra not in bajo, f"El resultado habla de pagos o costos: «{palabra}»"


def test_a7_exige_sesion(activada, monkeypatch):
    doble = _doble(monkeypatch, "renovada")
    c = Client()
    c.cookies.update(cliente().cookies)
    respuesta = c.post(ruta_renovar())
    assert respuesta.status_code == 302 and reverse("entrar") in respuesta.url, respuesta.status_code
    assert doble.llamadas == 0


def test_a7_exige_permiso(activada, monkeypatch):
    doble = _doble(monkeypatch, "renovada")
    assert not activada["op"].tiene_permiso("administrar_licencia")
    respuesta = cliente(activada["op"]).post(ruta_renovar())
    assert respuesta.status_code == 403, respuesta.status_code
    assert doble.llamadas == 0


@pytest.mark.parametrize("metodo", ["get", "put", "delete"])
def test_a7_solo_post(activada, monkeypatch, metodo):
    doble = _doble(monkeypatch, "renovada")
    respuesta = getattr(cliente(activada["dir"]), metodo)(ruta_renovar())
    assert respuesta.status_code == 405, respuesta.status_code
    assert doble.llamadas == 0


@pytest.mark.parametrize("resultado", RESULTADOS)
def test_a7_cada_resultado_muestra_su_texto_exacto(activada, monkeypatch, resultado):
    doble = _doble(monkeypatch, resultado)
    c = cliente(activada["dir"])
    respuesta = c.post(ruta_renovar(), follow=True)
    assert respuesta.status_code == 200, respuesta.status_code
    texto = texto_plano(respuesta)
    assert RESULTADOS[resultado] in texto, f"{resultado}: falta «{RESULTADOS[resultado]}»"
    for otro in TODOS:
        if otro != RESULTADOS[resultado]:
            assert otro not in texto, f"{resultado}: también dice «{otro}»"
    assert doble.llamadas <= 1
    if resultado != "apagada":
        assert doble.llamadas == 1, "No llamó a licencias.servicios.renovar()"
    _sin_textos_de_pago(texto)


@pytest.mark.parametrize("resultado", ["llaves", "otra_cosa", None])
def test_a7_resultado_desconocido_nunca_500(activada, monkeypatch, resultado):
    _doble(monkeypatch, resultado)
    respuesta = cliente(activada["dir"]).post(ruta_renovar(), follow=True)
    assert respuesta.status_code == 200, respuesta.status_code
    texto = texto_plano(respuesta)
    assert any(t in texto for t in TODOS), "No dijo nada en palabras llanas"
    _sin_textos_de_pago(texto)


def test_a7_sin_activar_pide_activar(personas, central, monkeypatch):
    # Licencias encendidas, pero esta instalación nunca se activó: lo que Central contestaría es un rechazo.
    _doble(monkeypatch, "rechazada")
    assert not servicios.instalacion().activada
    respuesta = cliente(personas["dir"]).post(ruta_renovar(), follow=True)
    assert respuesta.status_code == 200, respuesta.status_code
    assert SIN_ACTIVAR in texto_plano(respuesta)


def test_a7_el_boton_aparece_con_la_licencia_activada(activada):
    pagina = cliente(activada["dir"]).get(reverse("licencias:estado"))
    assert pagina.status_code == 200
    assert BOTON_RENOVAR in texto_plano(pagina), "Falta el botón «Actualizar mi licencia ahora»"
    assert any(f["accion"] == ruta_renovar() for f in formularios(pagina)), "El botón no envía (POST) a licencias:renovar"


def test_a7_control_sin_activar_no_aparece_el_boton(personas, central):
    assert not servicios.instalacion().activada
    pagina = cliente(personas["dir"]).get(reverse("licencias:estado"))
    assert pagina.status_code == 200
    assert BOTON_RENOVAR not in texto_plano(pagina)
