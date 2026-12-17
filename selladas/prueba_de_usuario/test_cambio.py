"""Ataque 6 del contrato 1.0.2: tras un cambio rechazado, el cuadro «Cambio a entregar» no presenta las piezas rechazadas
como «Entrega este cambio, con estas piezas».

Se reutiliza la instalación de fábrica y el cobro hasta confirmar de las selladas de pulido. Cobro de $350.00 con un
billete de $500.00: el cambio es $150.00 y la caja (fondo de pulido) tiene la combinación exacta $100 + $50.
"""
import re

import pytest

from selladas.pulido.ayudas import dinero, sin_prefijos
from selladas.pulido.test_billetes import _abrir, _cobro_hasta_confirmar, _instalar

from .ayudas import texto_plano

pytestmark = pytest.mark.django_db
RECHAZADAS = {
    "le_falta": {"c_10000": "1"},  # $100 de $150
    "le_sobra": {"c_10000": "2"},  # $200 de $150
    "otras_que_no_suman": {"c_5000": "1", "c_2000": "1"},  # $70 de $150
}
FRASE = "estas piezas"  # «Entrega este cambio, con estas piezas» (panel) y «Entrega exactamente estas piezas» (página completa)
MODOS = {"pagina": {}, "panel": {"panel": "1"}}


def _piezas_listadas(texto):
    """Lo que la pantalla lista tras «con estas piezas» (hasta la ayuda «Así tu caja…» o «Así las piezas…»), como {centavos: cuántas}."""
    tramo = re.split(r"Así (?:tu caja|las piezas)", texto.split(FRASE, 1)[1], maxsplit=1)[0]
    listadas = {}
    for cuantas, valor in re.findall(r"(\d+)\s*×\s*\$\s*([\d,]+(?:\.\d{1,2})?)", tramo):
        centavos = round(float(valor.replace(",", "")) * 100)
        listadas[centavos] = listadas.get(centavos, 0) + int(cuantas)
    return listadas


@pytest.mark.parametrize("modo", MODOS)
@pytest.mark.parametrize("caso", RECHAZADAS)
def test_a6_tras_rechazo_no_presenta_las_piezas_rechazadas(caso, modo):
    n = _instalar("escuela")
    _abrir(n)
    ruta, confirmar = _cobro_hasta_confirmar(n, importe="350", recibidas={"r_50000": "1"})
    antes = dinero()
    rechazadas = RECHAZADAS[caso]
    respuesta = n["c_op"].post(ruta, {**sin_prefijos(confirmar, "c_"), **rechazadas, **MODOS[modo]})
    assert respuesta.status_code == 200, respuesta.status_code
    assert dinero() == antes, "El cambio que no suma se aceptó"
    texto = texto_plano(respuesta)
    assert "$150.00" in texto, "Tras el rechazo no se muestra el importe del cambio"
    if FRASE in texto:
        listadas = _piezas_listadas(texto)
        rechazo = {int(nombre[2:]): int(v) for nombre, v in rechazadas.items()}
        assert listadas != rechazo, f"Presenta las piezas rechazadas como el cambio a entregar: {listadas}"
        assert sum(v * c for v, c in listadas.items()) == 15000, f"Las piezas que presenta no suman el cambio: {listadas}"
