import json
import re
from pathlib import Path

import pytest

from muestras import NEGOCIO, PADRE
from transferencias import instituciones

REPO = Path(__file__).resolve().parents[2]


def test_catalogo_completo_y_sin_repetidos():
    catalogo = instituciones.catalogo()
    assert len(catalogo.lista) == 93
    assert all(re.fullmatch(r"\d{5}", i.clave) and i.clave.endswith(i.clabe) for i in catalogo.lista)
    assert {i.clabe for i in catalogo.lista if i.derivada} == {"170", "660"}


def test_coincide_con_el_catalogo_del_programa():
    ruta = REPO / "datos" / "bancos.json"
    del_programa = {b["clave"]: b["nombre"] for b in json.loads(ruta.read_text(encoding="utf-8"))["bancos"]}
    assert {i.clabe: i.nombre for i in instituciones.catalogo().lista} == del_programa


@pytest.mark.parametrize(
    "clabe, clave",
    [(NEGOCIO, "40014"), (PADRE, "40012"), ("638180000000000000", "40638"), ("646180000000000000", "90646"), ("166", "37166")],
)
def test_de_clabe(clabe, clave):
    assert instituciones.de_clabe(clabe).clave == clave


@pytest.mark.parametrize("clabe", ["", "01", "999180000000000000", "0141800000"])
def test_de_clabe_desconocida(clabe):
    assert instituciones.de_clabe(clabe) is None


@pytest.mark.parametrize(
    "texto, clave",
    [
        ("BBVA MEXICO", "40012"), ("BBVA Bancomer", "40012"), ("Citibanamex", "40002"), ("Banco Mercantil del Norte", "40072"), ("Nu México", "40638"),
        ("NU", "40638"), ("Mercado Pago", "90722"), ("Spin by OXXO", "90728"), ("Banco Azteca", "40127"), ("AZTECA", "40127"), ("banregio", "40058"),
        ("HSBC", "40021"), ("Santander", "40014"), ("STP", "90646"), ("Ualá", "40138"), ("Hey Banco", "40167"),
    ],
)
def test_por_nombre_cuando_el_texto_dice_que_es_el_banco(texto, clave):
    assert instituciones.de_texto(texto, etiquetado=True).clave == clave


def test_en_texto_libre_ignora_palabras_comunes():
    catalogo = instituciones.catalogo()
    assert [i.clave for i in catalogo.en_texto("Transferiste desde BBVA a Santander")] == ["40012", "40014"]
    assert catalogo.en_texto("Nos vemos en Cuenca, donde la libertad azteca") == []
    assert instituciones.de_texto("pago de colegiatura desde mi app de Nu México").clave == "40638"
    assert instituciones.de_texto("BBVA y HSBC") is None


def test_xml_de_banxico_trae_nombres_cortos():
    for nombre in ("AFIRME", "BANORTE", "SPIN BY OXXO", "Mercado Pago W", "BaBien", "NUBANK"):
        assert instituciones.catalogo().por_nombre(nombre) is not None


def test_catalogo_invalido(tmp_path):
    ruta = tmp_path / "malo.json"
    ruta.write_text('{"instituciones": [{"clabe": "012", "clave": "40013", "nombre": "X"}]}', encoding="utf-8")
    with pytest.raises(instituciones.ErrorCatalogo):
        instituciones.leer(ruta)
    ruta.write_text('{"instituciones": [{"clabe": "012", "clave": "40012", "nombre": "X"}, {"clabe": "012", "clave": "40012", "nombre": "Y"}]}', encoding="utf-8")
    with pytest.raises(instituciones.ErrorCatalogo):
        instituciones.leer(ruta)
