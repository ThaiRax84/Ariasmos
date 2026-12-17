"""Ataque 9 del contrato 1.0.2: textos del punto 7 que se comprueban por pantalla.

- Factura de un recibo pagado en efectivo: la frase de «no deducible» solo cuando la factura es de colegiatura.
- Cobrar: una familia cuyo nombre ya empieza con «Familia» no sale como «Familia Familia …».
- Saludo del inicio según la hora local del negocio (5:00–11:59, 12:00–18:59, el resto).
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from cobros import libro
from cobros.models import Cargo, ConceptoCobro, Pago
from configuracion.models import Negocio
from pruebas.conftest import cliente
from pruebas.libro_ayudas import titular_activo, turno_de
from selladas.facturas.conftest import fijar, gente  # noqa: F401  (fixture de las selladas de facturas)
from titulares.models import Familia, Titular

from .ayudas import FRASE_EFECTIVO, texto_plano

pytestmark = pytest.mark.django_db


# ---- Factura de un recibo pagado en efectivo -------------------------------------------------------

def _pagar_en_efectivo(gente, titular, importe, recibidas):
    turno = turno_de(gente["op"])
    return libro.registrar_pago(titular, importe, Pago.EFECTIVO, gente["op"], turno=turno, piezas={"recibidas": recibidas, "cambio": {}}).recibo


def _pantalla_factura(gente, recibo):
    respuesta = cliente(gente["fact"]).get(reverse("facturas:del_recibo", args=[recibo.pk]))
    assert respuesta.status_code == 200, respuesta.status_code
    return texto_plano(respuesta)


def test_a9_factura_de_inscripcion_en_efectivo_sin_la_frase(gente):
    fijar("facturas_colegiaturas", 1)
    titular = titular_activo(gente["op"], gente["sup"], "Ana")  # con su cargo de Inscripción ($1,000.00)
    assert Cargo.objects.filter(titular=titular, concepto__nombre="Inscripción").exists()
    assert not Cargo.objects.filter(titular=titular, concepto__nombre="Colegiatura").exists()
    recibo = _pagar_en_efectivo(gente, titular, 100000, {"100000": 1})
    assert FRASE_EFECTIVO not in _pantalla_factura(gente, recibo), "La factura de una inscripción dice que «esta colegiatura no es deducible»"


def test_a9_control_factura_de_colegiatura_en_efectivo_con_la_frase(gente):
    fijar("facturas_colegiaturas", 1)
    titular = titular_activo(gente["op"], gente["sup"], "Beto", iniciales=())
    hoy = timezone.localdate()
    Cargo.objects.create(
        titular=titular, concepto=ConceptoCobro.objects.get(nombre="Colegiatura"), periodo=hoy.strftime("%Y-%m"),
        importe_original=250000, importe_final=250000, vencimiento=hoy, origen=Cargo.AUTOMATICO,
    )
    recibo = _pagar_en_efectivo(gente, titular, 250000, {"100000": 2, "50000": 1})
    assert FRASE_EFECTIVO in _pantalla_factura(gente, recibo)


# ---- Familia sin prefijo duplicado en Cobrar --------------------------------------------------------

@pytest.mark.parametrize("nombre,esperado", [("Familia Pérez", "Pérez"), ("Familia de los Ruiz", "de los Ruiz"), ("Gómez", "Familia Gómez")])
def test_a9_cobrar_no_duplica_familia(gente, nombre, esperado):
    familia = Familia.objects.create(nombre=nombre)
    titular = titular_activo(gente["op"], gente["sup"], "Carla", familia, iniciales=())
    assert Titular.objects.get(pk=titular.pk).familia_id == familia.pk
    c = cliente(gente["op"])
    for url in (reverse("cobros:buscar") + "?q=Carla", reverse("cobros:cobrar", args=[titular.pk]), reverse("cobros:cobrar", args=[titular.pk]) + "?panel=1"):
        respuesta = c.get(url)
        assert respuesta.status_code == 200, url
        texto = texto_plano(respuesta)
        assert "familia familia" not in texto.lower(), f"{url}: dice «Familia Familia»"
        assert esperado in texto or url.endswith("panel=1"), f"{url}: no muestra la familia"


# ---- Saludo según la hora local del negocio ---------------------------------------------------------

HORAS = [
    ((0, 30), "Buenas noches"),
    ((4, 59), "Buenas noches"),
    ((5, 0), "Buenos días"),
    ((11, 59), "Buenos días"),
    ((12, 0), "Buenas tardes"),
    ((18, 59), "Buenas tardes"),
    ((19, 0), "Buenas noches"),
    ((23, 59), "Buenas noches"),
]


@pytest.mark.parametrize("hora,saludo", HORAS, ids=[f"{h:02d}:{m:02d}" for (h, m), _ in HORAS])
def test_a9_saludo_por_hora_local(personas, monkeypatch, hora, saludo):
    zona = "America/Tijuana"
    Negocio.objects.filter(pk=1).update(zona_horaria=zona)
    c = cliente(personas["dir"])  # sesión nueva, sin «última actividad»
    # La vez más reciente (ya pasada) de esa hora en la zona del negocio: la sesión recién creada sigue vigente.
    ahora = datetime.now(ZoneInfo(zona))
    momento = ahora.replace(hour=hora[0], minute=hora[1], second=0, microsecond=0)
    if momento > ahora:
        momento -= timedelta(days=1)
    # El reloj del programa se fija en ese momento (en UTC, como lo da Django); la sesión sigue vigente.
    fijo = momento.astimezone(ZoneInfo("UTC"))
    monkeypatch.setattr(timezone, "now", lambda: fijo)
    respuesta = c.get(reverse("inicio"))
    assert respuesta.status_code == 200, respuesta.status_code
    texto = texto_plano(respuesta)
    otros = {"Buenos días", "Buenas tardes", "Buenas noches"} - {saludo}
    assert f"{saludo}," in texto, f"A las {hora[0]:02d}:{hora[1]:02d} ({zona}) no dice «{saludo}»"
    assert not any(f"{o}," in texto for o in otros)
