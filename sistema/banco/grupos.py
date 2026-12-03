import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import NamedTuple

from django.db.models import Q

from configuracion.models import Negocio, parametro
from nucleo import matricula as generador
from titulares.models import Titular

from . import lectura
from .models import Importacion, MovimientoBancario

MAXIMO_VENTANA = 7
MINIMO_CASI_IGUAL = 6
IGUAL, CASI, DISTINTO, SIN = "igual", "casi", "distinto", "sin"


def via_de(origen, adaptador):
    return (origen == Importacion.AVISO, adaptador)


def ventana():
    return min(max(int(parametro("dias_tolerancia_transferencia")), 0), MAXIMO_VENTANA)


def _rastreo(valor):
    return re.sub(r"[^0-9A-Z]", "", (valor or "").upper()).lstrip("0")


def _fecha(valor):
    return valor if isinstance(valor, date) else date.fromisoformat(valor)


def _texto(referencia, concepto):
    return lectura.normal(referencia), lectura.normal(concepto)


def _digitos(cuenta):
    return "".join(c for c in cuenta or "" if c in "0123456789")


def _misma_cuenta(una, otra):
    corta, larga = sorted((una, otra), key=len)
    return bool(corta) and (corta == larga or (len(corta) >= 4 and larga.endswith(corta)))


def _casi_igual(una, otra):
    corta, larga = sorted((una, otra), key=len)
    return len(corta) >= MINIMO_CASI_IGUAL and corta != larga and (larga.startswith(corta) or larga.endswith(corta))


def _misma_familia(titular, otro):
    return titular.pk == otro.pk or (titular.familia_id is not None and titular.familia_id == otro.familia_id)


class Fila(NamedTuple):
    fecha: date
    importe: int
    sentido: str
    rastreo: str
    texto: tuple


def _fila(datos):
    return Fila(_fecha(datos["fecha"]), datos["importe"], datos["sentido"], _rastreo(datos.get("rastreo")), _texto(datos.get("referencia", ""), datos.get("concepto", "")))


def llave_de_texto(datos):
    fila = _fila(datos)
    return (fila.fecha, fila.importe, fila.sentido, *fila.texto)


class Miembro(NamedTuple):
    fecha: date
    rastreo: str
    texto: tuple
    cuenta: str
    via: tuple
    importacion_id: int

    @property
    def es_comprobante(self):
        return self.via[0]


def _miembro(movimiento):
    importacion = movimiento.importacion
    return Miembro(
        movimiento.fecha, _rastreo(movimiento.rastreo), _texto(movimiento.referencia, movimiento.concepto),
        _digitos(movimiento.cuenta_pagador), via_de(importacion.origen, importacion.adaptador), movimiento.importacion_id,
    )


@dataclass(eq=False)
class Grupo:
    """Una transferencia: su raíz y los movimientos ligados a ella.

    `titulares` son los del pago o la sugerencia de la raíz (con ellos se liga un texto igual);
    `identidades` suman lo que dicen los textos de todos los miembros (con ellas se detiene un parecido).
    """

    raiz: MovimientoBancario
    miembros: list = field(default_factory=list)
    titulares: list = field(default_factory=list)
    identidades: list = field(default_factory=list)

    def __post_init__(self):
        self.datos, self.vias, self.importaciones, self.rastreos = [], set(), set(), set()
        for movimiento in self.todos:
            self._anotar(movimiento)

    def _anotar(self, movimiento):
        miembro = _miembro(movimiento)
        self.datos.append(miembro)
        self.vias.add(miembro.via)
        self.importaciones.add(miembro.importacion_id)
        if miembro.rastreo:
            self.rastreos.add(miembro.rastreo)

    def agregar(self, movimiento):
        self.miembros.append(movimiento)
        self._anotar(movimiento)

    @property
    def todos(self):
        return [self.raiz, *self.miembros]

    def a_menos_de(self, fecha, dias):
        return any(abs((m.fecha - fecha).days) <= dias for m in self.datos)

    def comparar(self, rastreo):
        if not rastreo or not self.rastreos:
            return SIN
        if rastreo in self.rastreos:
            return IGUAL
        return CASI if any(_casi_igual(rastreo, propio) for propio in self.rastreos) else DISTINTO

    def con_texto(self, texto):
        return any(m.texto == texto for m in self.datos)

    def con_texto_de_estado_de_cuenta(self, texto, fecha):
        return any(m.texto == texto and m.fecha == fecha and not m.es_comprobante for m in self.datos)

    def misma_cuenta(self, cuenta):
        return any(_misma_cuenta(cuenta, m.cuenta) for m in self.datos)

    def de_la_raiz(self, titular):
        return any(_misma_familia(titular, otro) for otro in self.titulares)

    def de_la_familia(self, titular):
        return any(_misma_familia(titular, otro) for otro in self.identidades)


def _del_pago_o_pendiente(raiz, nombrados):
    if raiz.estado == MovimientoBancario.APLICADO:
        return [raiz.pago.titular]
    if raiz.estado == MovimientoBancario.POR_IDENTIFICAR:
        return [t for t in (raiz.propuesta, nombrados.get(raiz.sugerencia)) if t is not None]
    return []


def _matriculas_del_texto(movimientos, longitud):
    encontradas = set()
    for movimiento in movimientos:
        for texto in (movimiento.referencia, movimiento.concepto):
            encontradas.update(generador.extraer_candidatas(texto or "", longitud))
    return encontradas


def _identidades(raiz, del_texto, nombrados):
    personas = [raiz.pago.titular if raiz.pago_id else None, raiz.propuesta, nombrados.get(raiz.sugerencia)]
    personas += [nombrados.get(matricula) for matricula in del_texto]
    return list({t.pk: t for t in personas if t is not None}.values())


def _armar(ids):
    raices = list(MovimientoBancario.objects.filter(pk__in=ids).select_related("importacion", "pago__titular", "pago__recibo", "propuesta").order_by("id"))
    miembros = defaultdict(list)
    for miembro in MovimientoBancario.objects.filter(mismo_que_id__in=ids).select_related("importacion").order_by("id"):
        miembros[miembro.mismo_que_id].append(miembro)
    negocio = Negocio.actual()
    del_texto = {r.pk: _matriculas_del_texto([r, *miembros[r.pk]], negocio.longitud_matricula if negocio else 7) for r in raices}
    matriculas = {r.sugerencia for r in raices if r.sugerencia}.union(*del_texto.values())
    nombrados = {t.matricula: t for t in Titular.objects.filter(matricula__in=matriculas)}
    return [Grupo(r, miembros[r.pk], _del_pago_o_pendiente(r, nombrados), _identidades(r, del_texto[r.pk], nombrados)) for r in raices]


class Candidatos:
    """Los grupos con los que algo de un archivo puede parecerse; se cargan una sola vez por archivo."""

    def __init__(self, grupos, de_otro_importe, dias):
        self.dias = dias
        self._por_importe = defaultdict(list)
        for grupo in grupos:
            self._por_importe[(grupo.raiz.sentido, grupo.raiz.importe)].append(grupo)
        self._de_otro_importe = de_otro_importe

    def de(self, sentido, importe):
        return self._por_importe.get((sentido, importe), [])

    def con_otro_importe(self, fila, importacion_id):
        parecidos = self._de_otro_importe.get(fila.rastreo, ())
        return any(i != fila.importe and importacion != importacion_id and abs((f - fila.fecha).days) <= self.dias for i, f, importacion in parecidos)


def _datos_de(movimiento):
    return {"fecha": movimiento.fecha, "importe": movimiento.importe, "sentido": movimiento.sentido, "rastreo": movimiento.rastreo}


def cargar(cuenta_id, filas):
    filas = [_fila(f) for f in filas]
    claves = {(f.sentido, f.importe) for f in filas}
    rastreos = {f.rastreo for f in filas} - {""}
    cerca = {f.fecha + timedelta(days=k) for f in filas for k in range(-MAXIMO_VENTANA, MAXIMO_VENTANA + 1)}
    importes = [f.importe for f in filas]
    por_fecha = Q(fecha__range=(min(cerca), max(cerca)))
    por_rastreo = ~Q(rastreo="") & Q(importe__range=(min(importes), max(importes)))
    vistos = MovimientoBancario.objects.filter(cuenta_id=cuenta_id).filter(por_fecha | por_rastreo).values_list("pk", "mismo_que_id", "sentido", "importe", "fecha", "rastreo", "importacion_id")
    ids, de_otro_importe = set(), defaultdict(list)
    for pk, raiz, sentido, importe, fecha, rastreo, importacion_id in vistos:
        rastreo = _rastreo(rastreo)
        if (sentido, importe) in claves and (fecha in cerca or rastreo in rastreos):
            ids.add(raiz or pk)
        if rastreo in rastreos and fecha in cerca:
            de_otro_importe[rastreo].append((importe, fecha, importacion_id))
    return Candidatos(_armar(ids), de_otro_importe, ventana())


def de_movimiento(movimiento):
    return cargar(movimiento.cuenta_id, [_datos_de(movimiento)])


def grupo_de(raiz):
    return _armar({raiz.pk})[0]


def _liga_por_texto(grupo, fila, via, titular, filas_iguales):
    if via[0] or titular is None or filas_iguales != 1 or not any(fila.texto):
        return False
    return grupo.comparar(fila.rastreo) == SIN and grupo.con_texto_de_estado_de_cuenta(fila.texto, fila.fecha) and grupo.de_la_raiz(titular)


def buscar_el_mismo(candidatos, datos, via, importacion_id=None, titular=None, filas_iguales=1):
    """Devuelve (grupo al que se liga, es dudoso, raíz más antigua con la que se parece)."""
    fila = _fila(datos)
    del_importe = [g for g in candidatos.de(fila.sentido, fila.importe) if via not in g.vias]
    con_rastreo = [g for g in del_importe if g.comparar(fila.rastreo) == IGUAL]
    en_plazo = [g for g in con_rastreo if g.a_menos_de(fila.fecha, MAXIMO_VENTANA)]
    ligan = en_plazo + [g for g in del_importe if _liga_por_texto(g, fila, via, titular, filas_iguales)]
    posibles = ligan + [g for g in con_rastreo if g not in en_plazo]
    if len(posibles) == 1 and ligan:
        return ligan[0], False, None
    if posibles:
        return None, True, min(posibles, key=lambda g: g.raiz.pk).raiz
    return None, candidatos.con_otro_importe(fila, importacion_id), None


def parecido_sin_titular(movimiento, via, candidatos=None):
    candidatos = candidatos or de_movimiento(movimiento)
    texto = _texto(movimiento.referencia, movimiento.concepto)
    iguales = [g for g in candidatos.de(movimiento.sentido, movimiento.importe) if via not in g.vias and g.a_menos_de(movimiento.fecha, candidatos.dias) and g.con_texto(texto)]
    return iguales[0].raiz if len(iguales) == 1 else None


def _se_parece(grupo, movimiento, titular, dias):
    if grupo.raiz.pk in (movimiento.pk, movimiento.mismo_que_id) or movimiento.importacion_id in grupo.importaciones:
        return False
    if not grupo.a_menos_de(movimiento.fecha, dias) or grupo.comparar(_rastreo(movimiento.rastreo)) == DISTINTO:
        return False
    return grupo.de_la_familia(titular) or grupo.misma_cuenta(_digitos(movimiento.cuenta_pagador))


def parecido(movimiento, titular, candidatos=None):
    candidatos = candidatos or de_movimiento(movimiento)
    parecidos = [g for g in candidatos.de(movimiento.sentido, movimiento.importe) if _se_parece(g, movimiento, titular, candidatos.dias)]
    return min(parecidos, key=lambda g: g.raiz.pk).raiz if parecidos else None
