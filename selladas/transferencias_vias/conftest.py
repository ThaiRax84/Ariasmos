from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)
from selladas.transferencias.conftest import sin_temporizadores  # noqa: F401  ningún temporizador real; el tiempo no corre solo

from .ayudas import escuela  # noqa: F401
