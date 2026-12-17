"""Ataques 3 y 4 del contrato 1.0.2: confirmar la contraseña en medio de un envío de formulario (aprobar una computadora).

Se recorren las pantallas reales: Equipos → botón Aprobar (sin confirmación reciente) → «Confirma tu contraseña» → regreso.
El navegador manda en cada envío el encabezado Referer con la página del formulario (es la «página desde la que se envió»).
"""
import pytest
from django.urls import reverse

from cuentas.models import Dispositivo
from pruebas.conftest import CONTRASENA, cliente
from selladas.cupo_equipos.ayudas import pendiente

from .ayudas import AVISO_CONFIRMADA, SERVIDOR, datos_de, formulario_con, formulario_hacia, ruta_final, texto_plano

pytestmark = pytest.mark.django_db
EXTERNAS = ["//otro.sitio", "https://otro.sitio", "https://otro.sitio/cuentas/dispositivos/", "http://otro.sitio/"]


def _enviar_aprobar(c, dispositivo, referer):
    equipos = reverse("dispositivos")
    pagina = c.get(equipos)
    assert pagina.status_code == 200
    accion = reverse("dispositivo_aprobar", args=[dispositivo.pk])
    datos = {**datos_de(formulario_hacia(pagina, accion)), "nombre": "Caja 3"}
    return c.post(accion, datos, follow=True, HTTP_REFERER=referer)


def _confirmar(c, pantalla, cambiar_ocultos=None):
    """Llena «Confirma tu contraseña» tal como viene y la envía; `cambiar_ocultos` sustituye los campos ocultos que traigan una dirección."""
    assert "Confirma tu contraseña" in texto_plano(pantalla), "No se pidió confirmar la contraseña"
    url = ruta_final(pantalla)
    formulario = formulario_con(pantalla, "contrasena")
    datos = {**datos_de(formulario), "contrasena": CONTRASENA}
    if cambiar_ocultos is not None:
        for nombre, valor in list(datos.items()):
            if nombre != "contrasena" and isinstance(valor, str) and valor.startswith("/"):
                datos[nombre] = cambiar_ocultos
    destino = formulario["accion"] or url
    return c.post(destino, datos, follow=True, HTTP_REFERER=SERVIDOR + url)


def _sin_salir(respuesta):
    for url, codigo in respuesta.redirect_chain:
        assert "otro.sitio" not in url, f"Redirigió a una dirección externa: {url}"
    assert respuesta.status_code != 405, f"Terminó en 405 (abrió como página una dirección que solo acepta envíos): {ruta_final(respuesta)}"


@pytest.fixture
def gente(personas):
    return personas


def test_a3_tras_confirmar_regresa_a_equipos_con_aviso_y_al_reenviar_se_aprueba(gente):
    c = cliente(gente["dir"], reingreso=False)
    dispositivo = pendiente()
    equipos = reverse("dispositivos")
    pantalla = _enviar_aprobar(c, dispositivo, SERVIDOR + equipos)
    assert pantalla.status_code == 200
    final = _confirmar(c, pantalla)
    _sin_salir(final)
    assert final.status_code == 200, final.status_code
    assert ruta_final(final).split("?")[0] == equipos, f"Terminó en {ruta_final(final)}, no en Equipos"
    assert AVISO_CONFIRMADA in texto_plano(final)
    fresco = Dispositivo.objects.get(pk=dispositivo.pk)
    assert fresco.estado == Dispositivo.PENDIENTE and fresco.aprobado_en is None, "La confirmación aprobó sola la computadora"
    # Al presionar otra vez el botón (ya con la confirmación reciente) se aprueba.
    otra_vez = _enviar_aprobar(c, dispositivo, SERVIDOR + equipos)
    assert otra_vez.status_code == 200
    assert Dispositivo.objects.get(pk=dispositivo.pk).estado == Dispositivo.APROBADO


@pytest.mark.parametrize("externa", EXTERNAS)
def test_a4_referer_externo_no_sale_y_cae_en_inicio(gente, externa):
    c = cliente(gente["dir"], reingreso=False)
    dispositivo = pendiente()
    pantalla = _enviar_aprobar(c, dispositivo, externa)
    _sin_salir(pantalla)
    final = _confirmar(c, pantalla)
    _sin_salir(final)
    assert final.status_code == 200
    assert ruta_final(final) == reverse("inicio"), f"Con Referer {externa} terminó en {ruta_final(final)}"
    assert Dispositivo.objects.get(pk=dispositivo.pk).estado == Dispositivo.PENDIENTE


@pytest.mark.parametrize("externa", EXTERNAS)
def test_a4_campo_oculto_alterado_no_sale_y_cae_en_inicio(gente, externa):
    c = cliente(gente["dir"], reingreso=False)
    dispositivo = pendiente()
    pantalla = _enviar_aprobar(c, dispositivo, SERVIDOR + reverse("dispositivos"))
    final = _confirmar(c, pantalla, cambiar_ocultos=externa)
    _sin_salir(final)
    assert final.status_code == 200
    assert ruta_final(final) in (reverse("inicio"), reverse("dispositivos")), ruta_final(final)
    assert Dispositivo.objects.get(pk=dispositivo.pk).estado == Dispositivo.PENDIENTE


@pytest.mark.parametrize("externa", EXTERNAS)
def test_a4_control_siguiente_externo_en_la_direccion_cae_en_inicio(gente, externa):
    c = cliente(gente["dir"], reingreso=False)
    pantalla = c.get(reverse("confirmar"), {"siguiente": externa}, follow=True)
    final = _confirmar(c, pantalla)
    _sin_salir(final)
    assert final.status_code == 200 and ruta_final(final) == reverse("inicio"), ruta_final(final)
