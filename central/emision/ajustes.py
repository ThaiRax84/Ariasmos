from .models import Ajuste

AJUSTES = {
    "dias_vigencia": (30, 1, 366),
    "dias_gracia": (14, 0, 90),
    "dias_codigo": (7, 1, 90),
    "minutos_tolerancia": (10, 1, 60),
    "rechazos_por_hora": (30, 1, 10000),
    "equipos_base": (3, 1, 99),
    "equipos_maximo": (4, 1, 99),
    "minutos_enlace": (10, 2, 30),
    "avisos_maximo": (24, 0, 500),
    "turno_plazo": (5, 2, 30),
    "turno_espera": (12, 2, 13),
    "turnos_maximo": (6, 0, 6),
    "turnos_por_equipo": (2, 1, 8),
}


def valor(clave):
    omision, minimo, maximo = AJUSTES[clave]
    guardado = (
        Ajuste.objects.filter(clave=clave).values_list("valor", flat=True).first()
    )
    return (
        guardado if guardado is not None and minimo <= guardado <= maximo else omision
    )
