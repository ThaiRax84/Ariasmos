import os
import secrets
from pathlib import Path

import pytest

from .ayudas import (
    Hijo,
    armar_recursos,
    copiar_instancia,
    entorno,
    exigir_lanzador,
    manage,
)


@pytest.fixture(scope="session")
def plantilla(tmp_path_factory):
    """Instancia creada y migrada por el propio lanzador (pasos 3 y 6 de 5.2), con umask del padre 022."""
    exigir_lanzador()
    anterior = os.umask(0o022)
    raiz = tmp_path_factory.mktemp("plantilla")
    recursos = armar_recursos(raiz)
    hogar = raiz / "hogar"
    hogar.mkdir(mode=0o700)
    datos = raiz / "datos"
    datos.mkdir(mode=0o700)
    instancia = datos / "instancia"
    env = entorno(hogar, instancia)
    manage(recursos, env, "inicializar", "--sin-https", limite=120)
    manage(recursos, env, "migrate", "--noinput", limite=900)
    yield instancia
    os.umask(anterior)


@pytest.fixture
def mac(tmp_path, plantilla):
    """Una «Mac» por prueba: recursos, hogar y su propia copia de la instancia."""
    recursos = armar_recursos(tmp_path)
    hogar = tmp_path / "hogar"
    hogar.mkdir(mode=0o700)
    datos = tmp_path / "datos"
    datos.mkdir(mode=0o700)
    instancia = copiar_instancia(plantilla, datos / "instancia")
    hijos = []

    class Mac:
        raiz = Path(tmp_path)

        def __init__(self):
            self.recursos, self.hogar, self.instancia = recursos, hogar, instancia
            self.env = entorno(hogar, instancia)

        def hijo(self, orden_hijo, entrada=None, registro=None):
            nuevo = Hijo(self.recursos, self.env, orden_hijo, registro or tmp_path / f"{orden_hijo}-{len(hijos)}.log", entrada)
            hijos.append(nuevo)
            return nuevo

        def servidor(self, secreto=None):
            secreto = secreto or secrets.token_hex(32)
            hijo = self.hijo("servidor", entrada=secreto + "\n")
            return hijo, hijo.esperar_listo(), secreto

        def manage(self, *argumentos):
            return manage(self.recursos, self.env, *argumentos)

    yield Mac()
    for hijo in hijos:
        hijo.matar()
