import sys

import pytest

from .doble import Doble

try:
    import enlace.servicios  # noqa: F401
except ImportError:
    sys.modules["enlace.servicios"] = Doble()


@pytest.fixture
def doble(monkeypatch):
    from enlace import vistas

    sustituto = Doble()
    monkeypatch.setattr(vistas, "servicios", sustituto)
    return sustituto
