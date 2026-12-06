"""Ataque 5 del contrato 1.0.2: el token nuevo del asistente sirve sin reiniciar y el anterior ya no.

El programa instalado lee el token (su huella, `token_asistente_hash`) del archivo de la instancia, `configuracion.json`
en la carpeta de datos (`COBRO_INSTANCIA`), y hoy lo copia a `settings.TOKEN_ASISTENTE_HASH` solo al arrancar.
La herramienta `instalacion/herramientas/token-nuevo.ps1` ejecuta `manage.py inicializar --nuevo-token`, que reescribe ese archivo.
Aquí se hace lo mismo: la carpeta de la instancia es temporal, el archivo lo crea `inicializar`, los ajustes se dejan
como quedarían al arrancar con el primer token y el token se cambia con `inicializar --nuevo-token`, sin recargar ajustes.
"""
import hashlib
import io
import re

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from configuracion.models import Negocio
from proyecto import instancia
from pruebas.test_asistente import paso_inicio

from .ayudas import texto_plano

pytestmark = pytest.mark.django_db
INCORRECTO = "El token de instalación no es correcto."


def _token(*argumentos):
    salida = io.StringIO()
    call_command("inicializar", *argumentos, stdout=salida)
    encontrado = re.search(r"^Token del asistente: (\S+)$", salida.getvalue(), re.M)
    assert encontrado, salida.getvalue()
    return encontrado.group(1)


@pytest.fixture
def instancia_en_disco(tmp_path, monkeypatch, settings):
    carpeta = tmp_path / "instancia"
    monkeypatch.setenv("COBRO_INSTANCIA", str(carpeta))
    primero = _token("--sin-https")
    assert instancia.ruta_archivo().exists()
    # Como `proyecto/ajustes.py` al arrancar el servicio con el primer token.
    settings.RUTA_INSTANCIA = str(instancia.carpeta())
    settings.TOKEN_ASISTENTE_HASH = instancia.leer()["token_asistente_hash"]
    assert settings.TOKEN_ASISTENTE_HASH == hashlib.sha256(primero.encode()).hexdigest()
    return primero


def _probar(token):
    return Client().post(reverse("asistente:inicio"), paso_inicio(token))


def _rechazado(token, cual):
    respuesta = _probar(token)
    assert respuesta.status_code == 200 and INCORRECTO in texto_plano(respuesta), f"El token {cual} se aceptó sin reiniciar"
    assert not Negocio.objects.exists()


def test_a5_control_el_token_de_arranque_sirve(instancia_en_disco):
    respuesta = _probar(instancia_en_disco)
    assert respuesta.status_code == 302 and respuesta.url == reverse("asistente:marca")


def test_a5_token_nuevo_en_su_archivo_sirve_y_el_anterior_no(instancia_en_disco):
    primero = instancia_en_disco
    segundo = _token("--nuevo-token")
    assert segundo != primero
    _rechazado(primero, "anterior")
    tercero = _token("--nuevo-token")
    _rechazado(segundo, "de la vuelta anterior")
    _rechazado(primero, "original")
    respuesta = _probar(tercero)
    assert respuesta.status_code == 302 and respuesta.url == reverse("asistente:marca"), "El token nuevo no se aceptó sin reiniciar"
