from dataclasses import dataclass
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


def via_de(origen, adaptador):
    return (origen == Importacion.AVISO, adaptador)


def ventana():
    return min(max(int(parametro("dias_tolerancia_transferencia")), 0), MAXIMO_VENTANA)


def _rastreo(valor):
    return (valor or "").strip().upper()


def _fecha(valor):
    return valor if isinstance(valor, date) else date.fromisoformat(valor)


def grupos_cercanos(cuenta_id, sentido, importe, fecha, excluir=()):
    dias = timedelta(days=ventana())
    raices = list(
        MovimientoBancario.objects.filter(
            cuenta_id=cuenta_id, sentido=sentido, importe=importe, mismo_que__isnull=True, fecha__range=(_fecha(fecha) - dias, _fecha(fecha) + dias)
        )
        .exclude(pk__in=[pk for pk in excluir if pk is not None])
        .select_related("importacion", "pago__titular", "pago__recibo", "propuesta")
        .order_by("id")
    )
    miembros = {}
    for miembro in MovimientoBancario.objects.filter(mismo_que_id__in=[r.pk for r in raices]).select_related("importacion").order_by("id"):
        miembros.setdefault(miembro.mismo_que_id, []).append(miembro)
    return [Grupo(raiz, miembros.get(raiz.pk, [])) for raiz in raices]


def grupo_de(raiz):
    return Grupo(raiz, list(MovimientoBancario.objects.filter(mismo_que=raiz).select_related("importacion").order_by("id")))


def _es_el_mismo(grupo, datos):
    rastreo, del_grupo = _rastreo(datos.get("rastreo")), grupo.rastreos
    if rastreo and del_grupo:
        return rastreo in del_grupo
    fecha, referencia, concepto = _fecha(datos["fecha"]), lectura.normal(datos.get("referencia", "")), lectura.normal(datos.get("concepto", ""))
    return any(m.fecha == fecha and lectura.normal(m.referencia) == referencia and lectura.normal(m.concepto) == concepto for m in grupo.todos)


def coincidencias(cuenta_id, datos, via):
    grupos = grupos_cercanos(cuenta_id, datos["sentido"], datos["importe"], datos["fecha"])
    return [g.raiz for g in grupos if via not in g.vias and _es_el_mismo(g, datos)]


def rastreo_con_otro_importe(cuenta_id, datos, importacion_id):
    rastreo = _rastreo(datos.get("rastreo"))
    if not rastreo:
        return False
    dias, fecha = timedelta(days=ventana()), _fecha(datos["fecha"])
    return (
        MovimientoBancario.objects.filter(cuenta_id=cuenta_id, rastreo__iexact=rastreo, fecha__range=(fecha - dias, fecha + dias))
        .exclude(importe=datos["importe"])
        .exclude(importacion_id=importacion_id)
        .exists()
    )


def buscar_el_mismo(cuenta_id, datos, via, importacion_id=None):
    raices = coincidencias(cuenta_id, datos, via)
    if len(raices) == 1:
        return raices[0], False
    return None, bool(raices) or rastreo_con_otro_importe(cuenta_id, datos, importacion_id)


def _de_la_familia(titular, titular_id, familia_id):
    return titular_id == titular.pk or (titular.familia_id is not None and familia_id == titular.familia_id)


def _titulares_sugeridos(grupos):
    matriculas = {g.raiz.sugerencia for g in grupos if g.raiz.estado == MovimientoBancario.POR_IDENTIFICAR and g.raiz.sugerencia}
    return {t.matricula: t for t in Titular.objects.filter(matricula__in=matriculas)}


def _aplicada_a_la_familia(grupo, titular):
    raiz = grupo.raiz
    return raiz.estado == MovimientoBancario.APLICADO and _de_la_familia(titular, raiz.pago.titular_id, raiz.pago.titular.familia_id)


def _por_identificar_para_la_familia(grupo, titular, sugeridos):
    raiz = grupo.raiz
    if raiz.estado != MovimientoBancario.POR_IDENTIFICAR:
        return False
    if raiz.propuesta_id and _de_la_familia(titular, raiz.propuesta_id, raiz.propuesta.familia_id):
        return True
    sugerido = sugeridos.get(raiz.sugerencia)
    return sugerido is not None and _de_la_familia(titular, sugerido.pk, sugerido.familia_id)


def _mismo_pagador(movimiento, grupo):
    return bool(movimiento.cuenta_pagador) and any(m.cuenta_pagador == movimiento.cuenta_pagador for m in grupo.todos)


def _con_otro_rastreo(movimiento, grupo):
    rastreo, del_grupo = _rastreo(movimiento.rastreo), grupo.rastreos
    return bool(rastreo and del_grupo and rastreo not in del_grupo)


def parecido(movimiento, titular):
    propios = (movimiento.pk, movimiento.mismo_que_id)
    grupos = [g for g in grupos_cercanos(movimiento.cuenta_id, movimiento.sentido, movimiento.importe, movimiento.fecha, propios) if movimiento.importacion_id not in g.importaciones]
    sugeridos = _titulares_sugeridos(grupos)
    for grupo in grupos:
        if _con_otro_rastreo(movimiento, grupo):
            continue
        if _aplicada_a_la_familia(grupo, titular) or _por_identificar_para_la_familia(grupo, titular, sugeridos) or _mismo_pagador(movimiento, grupo):
            return grupo.raiz
    return None
