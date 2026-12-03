from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)
import itertools
import threading
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.utils import timezone

from banco.models import TopeDiarioBanco
from configuracion.models import Parametro
from cuentas.models import PermisoRol
from pruebas.banco_ayudas import CLABE, cuenta_principal
from pruebas.libro_ayudas import preparar_conceptos

ZONA = ZoneInfo("America/Mexico_City")


def fijar(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": str(valor)})


class CepFalso:
    def __init__(self, cep):
        self.cep = cep
        self.llamadas = []
        self.ordenantes = itertools.count(1)
        self.responder("confirmado")

    def responder(self, estado, motivo="", monto=None, concepto="", referencia="", cuenta=CLABE):
        self.estado, self.motivo, self.monto = estado, motivo, monto
        self.concepto, self.referencia, self.cuenta = concepto, referencia, cuenta

    def __call__(self, fecha, criterio, valor, emisor, receptor, cuenta, monto_centavos, **opciones):
        cep = self.cep
        self.llamadas.append({"fecha": fecha, "criterio": criterio, "valor": valor, "emisor": emisor, "receptor": receptor, "cuenta": cuenta, "monto": monto_centavos})
        comunes = {"criterio": criterio, "emisor": emisor, "receptor": receptor}
        if self.estado == cep.CONFIRMADO:
            abono = timezone.localtime(timezone.now(), ZONA) - timedelta(minutes=5)
            # Cada pago llega desde una cuenta distinta para que ninguna regla de pagador aprendida decida por la matrícula.
            ordenante = cep.Cuenta(nombre="PERSONA FICTICIA", banco="BBVA MEXICO", cuenta=f"01218000{next(self.ordenantes):010d}")
            return cep.Resultado(
                cep.CONFIRMADO, estado_banxico="CEP", clave_rastreo=valor, referencia=self.referencia, fecha_operacion=abono.date(), abono=abono,
                monto=self.monto or monto_centavos, ordenante=ordenante, beneficiario=cep.Cuenta(nombre="NEGOCIO DE PRUEBA", banco="SANTANDER", cuenta=self.cuenta),
                concepto=self.concepto, **comunes,
            )
        if self.estado == cep.PENDIENTE:
            return cep.Resultado(cep.PENDIENTE, estado_banxico="En proceso", clave_rastreo=valor, monto=monto_centavos, **comunes)
        if self.estado == cep.NO_ENCONTRADO:
            return cep.Resultado(cep.NO_ENCONTRADO, **comunes)
        return cep.Resultado(self.estado, motivo=self.motivo)


class TemporizadorQuieto:
    creados = []

    def __init__(self, intervalo, funcion, args=None, kwargs=None):
        self.intervalo, self.funcion = intervalo, funcion
        self.daemon = True
        TemporizadorQuieto.creados.append(self)

    def start(self):
        pass

    def cancel(self):
        pass

    def is_alive(self):
        return False


# Ninguna prueba sale a Internet: toda consulta pasa por este falso, que además cuenta las llamadas.
@pytest.fixture
def cep_falso(monkeypatch):
    from transferencias import cep

    falso = CepFalso(cep)
    monkeypatch.setattr(cep, "consultar", falso)
    return falso


# Un temporizador real dispararía otra consulta a mitad de la prueba o dejaría hilos vivos al terminar.
# Va en todas las pruebas de esta carpeta: el tiempo solo avanza cuando la prueba llama agenda.vencidos(ahora).
@pytest.fixture(autouse=True)
def sin_temporizadores(monkeypatch):
    TemporizadorQuieto.creados = []
    monkeypatch.setattr(threading, "Timer", TemporizadorQuieto)
    try:
        from transferencias import agenda
    except ImportError:
        agenda = None
    if agenda is not None and hasattr(agenda, "Timer"):
        monkeypatch.setattr(agenda, "Timer", TemporizadorQuieto)
    return TemporizadorQuieto.creados


@pytest.fixture
def negocio(personas):
    cache.clear()
    preparar_conceptos()
    cuenta_principal()
    for dia in range(7):
        TopeDiarioBanco.objects.update_or_create(dia=dia, defaults={"importe": 10 ** 9})
    fijar("tope_aplicado_sin_respaldo", 10 ** 9)
    for usuario in personas.values():
        PermisoRol.objects.get_or_create(rol=usuario.rol, permiso="registrar_transferencias")
    PermisoRol.objects.get_or_create(rol=personas["dir"].rol, permiso="configurar_transferencias")
    return personas
