import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from configuracion.models import parametro
from titulares.models import Titular

from . import lectura
from .models import Importacion, MovimientoBancario

MAXIMO_VENTANA = 7


@dataclass
class Grupo:
    raiz: MovimientoBancario
    miembros: list
    titulares: list = field(default_factory=list)

    @property
    def todos(self):
        return [self.raiz, *self.miembros]

    @property
    def vias(self):
        return {via_de(m.importacion.origen, m.importacion.adaptador) for m in self.todos}

    @property
    def importaciones(self):
        return {m.importacion_id for m in self.todos}

    @property
    def rastreos(self):
        return {r for r in (_rastreo(m.rastreo) for m in self.todos) if r}

    def a_menos_de(self, fecha, dias):
        return any(abs((m.fecha - fecha).days) <= dias for m in self.todos)

    def con_texto(self, referencia, concepto, fecha=None):
        return any((fecha is None or m.fecha == fecha) and lectura.normal(m.referencia) == referencia and lectura.normal(m.concepto) == concepto for m in self.todos)


def via_de(origen, adaptador):
    return (origen == Importacion.AVISO, adaptador)


def ventana():
    return min(max(int(parametro("dias_tolerancia_transferencia")), 0), MAXIMO_VENTANA)


def _rastreo(valor):
    return re.sub(r"[^0-9A-Z]", "", (valor or "").upper())


def _fecha(valor):
    return valor if isinstance(valor, date) else date.fromisoformat(valor)


def _texto(datos):
    return lectura.normal(datos.get("referencia", "")), lectura.normal(datos.get("concepto", ""))


def llave_de_texto(datos):
    return (_fecha(datos["fecha"]), datos["importe"], datos["sentido"], *_texto(datos))


def _titulares_sugeridos(raices):
    matriculas = {r.sugerencia for r in raices if r.estado == MovimientoBancario.POR_IDENTIFICAR and r.sugerencia}
    return {t.matricula: t for t in Titular.objects.filter(matricula__in=matriculas)}


def _titulares_de(raiz, sugeridos):
    if raiz.estado == MovimientoBancario.APLICADO:
        return [raiz.pago.titular]
    if raiz.estado == MovimientoBancario.POR_IDENTIFICAR:
        return [t for t in (raiz.propuesta, sugeridos.get(raiz.sugerencia)) if t is not None]
    return []


def _armar(ids, excluir=()):
    ids = set(ids) - set(excluir)
    raices = list(MovimientoBancario.objects.filter(pk__in=ids).select_related("importacion", "pago__titular", "pago__recibo", "propuesta").order_by("id"))
    miembros = {}
    for miembro in MovimientoBancario.objects.filter(mismo_que_id__in=ids).select_related("importacion").order_by("id"):
        miembros.setdefault(miembro.mismo_que_id, []).append(miembro)
    sugeridos = _titulares_sugeridos(raices)
    return [Grupo(raiz, miembros.get(raiz.pk, []), _titulares_de(raiz, sugeridos)) for raiz in raices]


def grupos_cercanos(cuenta_id, sentido, importe, fecha, excluir=(), dias=None):
    fecha, margen = _fecha(fecha), timedelta(days=ventana() if dias is None else dias)
    cercanos = MovimientoBancario.objects.filter(cuenta_id=cuenta_id, sentido=sentido, importe=importe, fecha__range=(fecha - margen, fecha + margen))
    return _armar({raiz or pk for pk, raiz in cercanos.values_list("pk", "mismo_que_id")}, excluir)


def grupos_con_rastreo(cuenta_id, sentido, importe, rastreo):
    candidatos = MovimientoBancario.objects.filter(cuenta_id=cuenta_id, sentido=sentido, importe=importe).exclude(rastreo="")
    return _armar({raiz or pk for pk, raiz, valor in candidatos.values_list("pk", "mismo_que_id", "rastreo") if _rastreo(valor) == rastreo})


def grupo_de(raiz):
    return Grupo(raiz, list(MovimientoBancario.objects.filter(mismo_que=raiz).select_related("importacion").order_by("id")))


def _misma_familia(titular, otro):
    return titular.pk == otro.pk or (titular.familia_id is not None and titular.familia_id == otro.familia_id)


def _de_la_familia_del_grupo(titular, grupo):
    return any(_misma_familia(titular, otro) for otro in grupo.titulares)


def _se_liga_por_texto(grupo, datos, titular, filas_iguales):
    referencia, concepto = _texto(datos)
    if titular is None or filas_iguales != 1 or not (referencia or concepto):
        return False
    return grupo.con_texto(referencia, concepto, _fecha(datos["fecha"])) and _de_la_familia_del_grupo(titular, grupo)


def rastreo_con_otro_importe(cuenta_id, datos, importacion_id):
    rastreo = _rastreo(datos.get("rastreo"))
    if not rastreo:
        return False
    dias, fecha = timedelta(days=ventana()), _fecha(datos["fecha"])
    otros = (
        MovimientoBancario.objects.filter(cuenta_id=cuenta_id, fecha__range=(fecha - dias, fecha + dias))
        .exclude(rastreo="")
        .exclude(importe=datos["importe"])
        .exclude(importacion_id=importacion_id)
    )
    return any(_rastreo(valor) == rastreo for valor in otros.values_list("rastreo", flat=True))


def buscar_el_mismo(cuenta_id, datos, via, importacion_id=None, titular=None, filas_iguales=1):
    """Devuelve (raiz a la que se liga, es dudoso, raiz más antigua con la que se parece)."""
    fecha, rastreo = _fecha(datos["fecha"]), _rastreo(datos.get("rastreo"))
    sentido, importe = datos["sentido"], datos["importe"]
    con_rastreo = [g for g in grupos_con_rastreo(cuenta_id, sentido, importe, rastreo) if via not in g.vias] if rastreo else []
    en_plazo = [g for g in con_rastreo if g.a_menos_de(fecha, MAXIMO_VENTANA)]
    fuera_de_plazo = [g for g in con_rastreo if not g.a_menos_de(fecha, MAXIMO_VENTANA)]
    mismo_dia = grupos_cercanos(cuenta_id, sentido, importe, fecha, dias=0)
    por_texto = [g for g in mismo_dia if via not in g.vias and not (rastreo and g.rastreos) and _se_liga_por_texto(g, datos, titular, filas_iguales)]
    ligan = en_plazo + por_texto
    candidatos = ligan + fuera_de_plazo
    if len(candidatos) == 1 and ligan:
        return ligan[0].raiz, False, None
    if candidatos:
        return None, True, min(candidatos, key=lambda g: g.raiz.pk).raiz
    return None, rastreo_con_otro_importe(cuenta_id, datos, importacion_id), None


def parecido_sin_titular(movimiento, via):
    referencia, concepto = lectura.normal(movimiento.referencia), lectura.normal(movimiento.concepto)
    for grupo in grupos_cercanos(movimiento.cuenta_id, movimiento.sentido, movimiento.importe, movimiento.fecha, (movimiento.pk,)):
        if via not in grupo.vias and grupo.con_texto(referencia, concepto):
            return grupo.raiz
    return None


def _digitos(cuenta):
    return "".join(c for c in cuenta or "" if c in "0123456789")


def _misma_cuenta(una, otra):
    corta, larga = sorted((_digitos(una), _digitos(otra)), key=len)
    return bool(corta) and (corta == larga or (len(corta) >= 4 and larga.endswith(corta)))


def _mismo_pagador(movimiento, grupo):
    return any(_misma_cuenta(movimiento.cuenta_pagador, m.cuenta_pagador) for m in grupo.todos)


def _con_otro_rastreo(movimiento, grupo):
    rastreo, del_grupo = _rastreo(movimiento.rastreo), grupo.rastreos
    return bool(rastreo and del_grupo and rastreo not in del_grupo)


def parecido(movimiento, titular):
    propios = (movimiento.pk, movimiento.mismo_que_id)
    for grupo in grupos_cercanos(movimiento.cuenta_id, movimiento.sentido, movimiento.importe, movimiento.fecha, propios):
        if movimiento.importacion_id in grupo.importaciones or _con_otro_rastreo(movimiento, grupo):
            continue
        if _de_la_familia_del_grupo(titular, grupo) or _mismo_pagador(movimiento, grupo):
            return grupo.raiz
    return None
