"""Ataques 1 y 2 del contrato 1.0.2: importes con coma en dos pantallas de dinero distintas (cargo manual y tarifas)."""
import itertools

import pytest
from django.urls import reverse

from cobros.models import Cargo, ConceptoCobro
from pruebas.conftest import cliente
from pruebas.libro_ayudas import preparar_conceptos, titular_activo
from tarifas.models import TarifaAgrupacion
from titulares.models import Agrupacion

from .ayudas import MENSAJE_COMA, texto_plano

pytestmark = pytest.mark.django_db

VALIDOS_CON_COMA = [
    ("1,500", 150000),
    ("1,500.5", 150050),
    ("1,500.50", 150050),
    ("12,345,678.90", 1234567890),
    ("150,50", 15050),
    ("12,5", 1250),
]
INVALIDOS_CON_COMA = ["1.500,50", "1,50,00", "15,0000", ",50", "1,,5"]
# Control: sin coma se acepta igual que hoy.
SIN_COMA = [("150.50", 15050), ("1500", 150000), ("0.5", 50), ("12345678.90", 1234567890), ("$150.50", 15050)]
_numero = itertools.count(1)


@pytest.fixture
def base(personas):
    preparar_conceptos()
    extras = ConceptoCobro.objects.get(nombre="Extras")
    extras.importe_centavos = 5000
    extras.save()
    titular = titular_activo(personas["op"], personas["sup"], "Ana", iniciales=())
    return {**personas, "titular": titular, "extras": extras, "c_dir": cliente(personas["dir"]), "c_sup": cliente(personas["sup"])}


def _cargo_manual(base, importe):
    """Cargo manual de 1 unidad con importe propio (Dirección tiene el permiso de ajustes)."""
    antes = set(Cargo.objects.filter(titular=base["titular"], concepto=base["extras"]).values_list("pk", flat=True))
    respuesta = base["c_dir"].post(reverse("cobros:cargo_manual", args=[base["titular"].pk]), {"concepto": base["extras"].pk, "cantidad": 1, "importe_unitario": importe})
    assert respuesta.status_code < 500, respuesta.status_code
    nuevos = Cargo.objects.filter(titular=base["titular"], concepto=base["extras"]).exclude(pk__in=antes)
    return respuesta, [c.importe_original for c in nuevos]


def _tarifa(base, importe):
    grupo = Agrupacion.objects.create(nombre=f"Grupo {next(_numero)}")
    respuesta = base["c_sup"].post(reverse("tarifas:nueva", args=[base["extras"].pk]), {"agrupacion": grupo.pk, "importe_centavos": importe, "activa": "on"})
    assert respuesta.status_code < 500, respuesta.status_code
    return respuesta, list(TarifaAgrupacion.objects.filter(agrupacion=grupo).values_list("importe_centavos", flat=True))


PANTALLAS = {"cargo_manual": _cargo_manual, "tarifa": _tarifa}


@pytest.mark.parametrize("pantalla", PANTALLAS)
@pytest.mark.parametrize("entrada,centavos", VALIDOS_CON_COMA)
def test_a1_coma_valida_guarda_el_valor_exacto(base, pantalla, entrada, centavos):
    respuesta, guardados = PANTALLAS[pantalla](base, entrada)
    assert guardados == [centavos], f"{pantalla}: «{entrada}» guardó {guardados}, se esperaba [{centavos}]"
    assert respuesta.status_code == 302


@pytest.mark.parametrize("pantalla", PANTALLAS)
@pytest.mark.parametrize("entrada", INVALIDOS_CON_COMA)
def test_a1_coma_ambigua_se_rechaza_con_el_mensaje_y_sin_guardar(base, pantalla, entrada):
    respuesta, guardados = PANTALLAS[pantalla](base, entrada)
    assert guardados == [], f"{pantalla}: «{entrada}» se guardó como {guardados}"
    assert respuesta.status_code == 200
    assert MENSAJE_COMA in texto_plano(respuesta), f"{pantalla}: «{entrada}» sin el mensaje exacto"


@pytest.mark.parametrize("pantalla", PANTALLAS)
@pytest.mark.parametrize("entrada,centavos", SIN_COMA)
def test_a2_control_sin_coma_se_acepta_igual(base, pantalla, entrada, centavos):
    respuesta, guardados = PANTALLAS[pantalla](base, entrada)
    assert guardados == [centavos], f"{pantalla}: «{entrada}» guardó {guardados}"
    assert respuesta.status_code == 302
