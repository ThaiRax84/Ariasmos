from dataclasses import dataclass, field
from datetime import datetime, timezone


class ErrorEnlace(Exception):
    pass


class TodaviaNo(ErrorEnlace):
    pass


@dataclass
class EquipoVista:
    id_hex: str
    id_corto: str
    nombre: str
    desde: int
    propio: bool


@dataclass
class Resumen:
    activo: bool = False
    huella_corta: str = ""
    al_dia: bool = False
    conectado: bool = False
    detenido: str = ""
    detalle: str = ""
    aviso: str = ""
    equipos: list = field(default_factory=list)
    tope: int | None = None
    puede_encender: bool = True
    motivo: str = ""


@dataclass
class Hoja:
    clave_texto: str
    negocio: str
    huella_corta: str
    fecha: datetime


@dataclass
class Codigo:
    texto: str
    vence: datetime


PROPIO = "a" * 32
OTRO = "b" * 32


def resumen_encendido(**cambios):
    datos = {"activo": True, "huella_corta": "59-K3PX-9QAF", "al_dia": True, "conectado": True, "tope": 3, "puede_encender": False, "equipos": [EquipoVista(PROPIO, "AAAA-AAAA", "Caja Windows", 1, True), EquipoVista(OTRO, "BBBB-BBBB", "Caja Mac", 2, False)]}
    return Resumen(**{**datos, **cambios})


class Doble:
    ErrorEnlace = ErrorEnlace
    TodaviaNo = TodaviaNo

    def __init__(self):
        self.llamadas = []
        self.valor_resumen = Resumen()
        self.errores = {}

    def _llamar(self, nombre, *argumentos):
        self.llamadas.append((nombre, *argumentos))
        if nombre in self.errores:
            raise self.errores[nombre]

    def resumen(self):
        return self.valor_resumen

    def encender(self, nombre, usuario, request):
        self._llamar("encender", nombre)
        return Hoja("ABCD-EFGH-JKMN-PQRS", "11111111-2222-3333-4444-555555555555", "1-K3PX-9QAF", datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc))

    def nuevo_codigo(self, request):
        self._llamar("nuevo_codigo")
        return Codigo("K7QM-3XPA-9TRD", datetime(2026, 12, 17, 18, 30, tzinfo=timezone.utc))

    def aprobar(self, request, usuario):
        self._llamar("aprobar")
        return "Caja Mac"

    def dar_de_baja(self, equipo_hex, usuario, request):
        self._llamar("dar_de_baja", equipo_hex)
        return "Caja Mac"

    def pedir_union(self, request, codigo, nombre):
        self._llamar("pedir_union", codigo, nombre)

    def completar_union(self, request):
        self._llamar("completar_union")
