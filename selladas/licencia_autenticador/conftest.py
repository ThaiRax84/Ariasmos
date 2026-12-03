import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.cache import cache

from licencias import cliente as cliente_central
from licencias import llaves
from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)

from .ayudas import crudos


@pytest.fixture(autouse=True)
def sin_internet(monkeypatch):
    # Ninguna prueba habla con Central: cada una pone su doble; si alguna se olvida, falla en vez de salir a Internet.
    def prohibido(*args, **kwargs):
        raise AssertionError("Una prueba sellada intentó hablar con Central")

    monkeypatch.setattr(cliente_central, "enviar", prohibido)
    monkeypatch.setattr(cliente_central, "hora_central", lambda: None)
    monkeypatch.setattr(cliente_central, "_pedir", prohibido)


@pytest.fixture(autouse=True)
def intentos_limpios():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def encender(tmp_path, monkeypatch):
    """Licencias encendidas como en las selladas de producto: llaves.json propio con una llave de prueba generada al vuelo."""

    def _encender():
        privada = Ed25519PrivateKey.generate()
        ruta = tmp_path / "llaves.json"
        ruta.write_text(json.dumps({"licencias": [base64.b64encode(crudos(privada)).decode()]}), encoding="utf-8")
        monkeypatch.setattr(llaves, "RUTA", ruta)
        return privada

    return _encender


@pytest.fixture
def central(encender):
    return encender()
