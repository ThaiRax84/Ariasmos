import sys
from pathlib import Path

import pytest

HERRAMIENTAS = str(Path(__file__).resolve().parents[2] / "herramientas" / "transferencias")
if HERRAMIENTAS not in sys.path:
    sys.path.insert(0, HERRAMIENTAS)


@pytest.fixture
def servidor(monkeypatch):
    from muestras import servidor_local

    for variable in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(variable, raising=False)
    with servidor_local() as base:
        yield base
