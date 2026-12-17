import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from nucleo import marca

RAIZ = Path(__file__).resolve().parents[1]


def _leer(ruta):
    return (RAIZ / ruta).read_text(encoding="utf-8-sig")


def test_marca_cs_coincide_con_marca_py():
    texto = _leer("escritorio/Nucleo/Marca.cs")
    assert re.search(rf'public const string Nombre = "{marca.NOMBRE}";', texto)
    assert re.search(rf'public const string Secundario = "{marca.NOMBRE_SECUNDARIO}";', texto)


def test_el_instalador_define_el_mismo_nombre():
    assert f'#define NombreVisible "{marca.NOMBRE}"' in _leer("instalacion/ariasmos.iss")


def test_propiedades_del_exe_dicen_el_nombre():
    assert f"<Product>{marca.NOMBRE}</Product>" in _leer("escritorio/Directory.Build.props")
    for proyecto in ("escritorio/Ariasmos/Ariasmos.csproj", "escritorio/Nucleo/Ariasmos.Nucleo.csproj"):
        assert f"<AssemblyTitle>{marca.NOMBRE}</AssemblyTitle>" in _leer(proyecto)
    assert f"<Description>{marca.NOMBRE}</Description>" in _leer("escritorio/Ariasmos/Ariasmos.csproj")


@pytest.mark.parametrize("servicio", ["AriasmosWeb", "AriasmosTrabajador", "AriasmosTLS"])
def test_los_servicios_muestran_el_nombre_pero_conservan_su_id(servicio):
    raiz = ET.fromstring(_leer(f"instalacion/servicios/{servicio}.xml"))
    assert raiz.findtext("id") == servicio
    assert raiz.findtext("name").startswith(f"{marca.NOMBRE} ")
