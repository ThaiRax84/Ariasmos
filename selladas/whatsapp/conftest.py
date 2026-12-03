import socket

import pytest

from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)


class CentralQueFalla:
    """Sustituye al cliente de Central: en la fase 19 los mensajes no pasan por Central."""

    def __init__(self):
        self.llamadas = []

    def __call__(self, *args, **kwargs):
        self.llamadas.append(args)
        raise AssertionError(f"se llamó al cliente de Central: {args[:1]}")


@pytest.fixture(autouse=True)
def sin_central_ni_red(monkeypatch):
    from licencias import cliente as cliente_central
    from licencias import servicios as licencias

    falso = CentralQueFalla()
    monkeypatch.setattr(cliente_central, "enviar", falso)
    monkeypatch.setattr(licencias, "pedir", falso)

    def sin_red(*args, **kwargs):
        raise AssertionError("una prueba sellada intentó salir a la red")

    monkeypatch.setattr(socket.socket, "connect", sin_red)
    monkeypatch.setattr(socket, "create_connection", sin_red)
    yield falso
    assert falso.llamadas == [], "el programa usó el cliente de Central"
