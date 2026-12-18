import pytest

from .ayudas import Red


@pytest.fixture
def armar_red(tmp_path):
    redes = []

    def armar(computadoras):
        red = Red(tmp_path / f"red{len(redes)}", computadoras)
        redes.append(red)
        return red

    yield armar
    for red in redes:
        red.cerrar()
