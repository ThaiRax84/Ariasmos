import socket

import pytest
from django.core.cache import cache

from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)


@pytest.fixture(autouse=True)
def sin_central_ni_red(monkeypatch):
    # Ninguna prueba sale a Internet: Central se sustituye por algo que falla y la red queda cortada.
    from licencias import cliente as cliente_central

    def prohibido(*args, **kwargs):
        raise AssertionError("Una prueba sellada intentó hablar con Central o salir a la red")

    monkeypatch.setattr(cliente_central, "enviar", prohibido)
    monkeypatch.setattr(cliente_central, "_pedir", prohibido)
    monkeypatch.setattr(cliente_central, "hora_central", lambda: None)
    monkeypatch.setattr(socket.socket, "connect", prohibido)
    monkeypatch.setattr(socket, "create_connection", prohibido)


@pytest.fixture(autouse=True)
def cache_limpia():
    cache.clear()
    yield
    cache.clear()
