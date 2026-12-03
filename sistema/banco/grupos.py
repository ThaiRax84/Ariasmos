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
from .models import CuentaBancaria, Importacion, MovimientoBancario

MAXIMO_VENTANA = 7
MINIMO_CASI_IGUAL = 6
TANDA = 30000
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


def _claves_de_titular(titular):
    claves = {("t", titular.pk)}
    if titular.familia_id is not None:
        claves.add(("f", titular.familia_id))
    return claves


def _claves_de_cuenta(cuenta):
    return {("c", cuenta[-4:])} if cuenta else set()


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
    de_cuenta: int

    @property
    def es_comprobante(self):
        return self.via[0]


def _miembro(movimiento):
    importacion = movimiento.importacion
    return Miembro(
        movimiento.fecha, _rastreo(movimiento.rastreo), _texto(movimiento.referencia, movimiento.concepto),
        _digitos(movimiento.cuenta_pagador), via_de(importacion.origen, importacion.adaptador), movimiento.importacion_id, movimiento.cuenta_id,
    )


# `titulares` son los del pago o la sugerencia de la raíz (con ellos se liga un texto igual);
# `identidades` suman lo que dicen los textos de todos los miembros (con ellas se detiene un parecido).
@dataclass(eq=False)
class Grupo:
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
        return miembro

    def agregar(self, movimiento):
        self.miembros.append(movimiento)
        return self._anotar(movimiento)

    @property
    def todos(self):
        return [self.raiz, *self.miembros]

    def a_menos_de(self, fecha, dias):
        return any(abs((m.fecha - fecha).days) <= dias for m in self.datos)

    def claves_de_identidad(self):
        return set().union(*(_claves_de_titular(t) for t in self.identidades))

    def comparar(self, rastreo):
        if not rastreo or not self.rastreos:
            return SIN
        if rastreo in self.rastreos:
            return IGUAL
        return CASI if any(_casi_igual(rastreo, propio) for propio in self.rastreos) else DISTINTO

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


def _en_tandas(valores):
    valores = sorted(valores)
    for inicio in range(0, len(valores), TANDA):
        yield valores[inicio:inicio + TANDA]


def _raices(ids):
    for tanda in _en_tandas(ids):
        yield from MovimientoBancario.objects.filter(pk__in=tanda).select_related("importacion", "pago__titular", "pago__recibo", "propuesta").order_by("id")


def _miembros_de(ids):
    miembros = defaultdict(list)
    for tanda in _en_tandas(ids):
        for miembro in MovimientoBancario.objects.filter(mismo_que_id__in=tanda).select_related("importacion").order_by("id"):
            miembros[miembro.mismo_que_id].append(miembro)
    return miembros


def _titulares_por_matricula(matriculas):
    return {t.matricula: t for tanda in _en_tandas(matriculas) for t in Titular.objects.filter(matricula__in=tanda)}


def _armar(ids):
    raices = list(_raices(ids))
    miembros = _miembros_de(ids)
    negocio = Negocio.actual()
    del_texto = {r.pk: _matriculas_del_texto([r, *miembros[r.pk]], negocio.longitud_matricula if negocio else 7) for r in raices}
    matriculas = {r.sugerencia for r in raices if r.sugerencia}.union(*del_texto.values())
    nombrados = _titulares_por_matricula(matriculas)
    return [Grupo(r, miembros[r.pk], _del_pago_o_pendiente(r, nombrados), _identidades(r, del_texto[r.pk], nombrados)) for r in raices]


_VACIO = frozenset()


# Se cargan una sola vez por archivo y se indexan: cada fila mira solo los grupos que pueden importarle.
# El rastreo y el parecido miran todas las cuentas del negocio; el texto solo las `cuentas_propias` (la de la fila y las que comparten su CLABE).
class Candidatos:
    def __init__(self, grupos, de_otro_importe, dias, cuentas_propias):
        self.dias = dias
        self.cuentas_propias = cuentas_propias
        self._de_otro_importe = de_otro_importe
        self._por_fecha = defaultdict(lambda: defaultdict(set))
        self._por_clave = defaultdict(set)
        self._por_rastreo = defaultdict(set)
        self._por_texto = defaultdict(set)
        self._por_texto_y_fecha = defaultdict(set)
        for grupo in grupos:
            for clave in grupo.claves_de_identidad():
                self._por_clave[_base(grupo) + clave].add(grupo)
            for miembro in grupo.datos:
                self._indexar(grupo, miembro)

    def _indexar(self, grupo, miembro):
        base = _base(grupo)
        self._por_fecha[base][miembro.fecha].add(grupo)
        for clave in _claves_de_cuenta(miembro.cuenta):
            self._por_clave[base + clave].add(grupo)
        if miembro.rastreo:
            self._por_rastreo[base + (miembro.rastreo,)].add(grupo)
        self._por_texto[base + (miembro.texto,)].add(grupo)
        if not miembro.es_comprobante and miembro.de_cuenta in self.cuentas_propias:
            self._por_texto_y_fecha[base + (miembro.texto, miembro.fecha)].add(grupo)

    def agregar(self, grupo, movimiento):
        self._indexar(grupo, grupo.agregar(movimiento))

    def con_rastreo(self, fila):
        return self._por_rastreo.get((fila.sentido, fila.importe, fila.rastreo), _VACIO)

    def con_texto_el_mismo_dia(self, fila):
        return self._por_texto_y_fecha.get((fila.sentido, fila.importe, fila.texto, fila.fecha), _VACIO)

    def _en_ventana(self, sentido, importe, fecha, base):
        por_fecha = self._por_fecha.get((sentido, importe), {})
        return set().union(*(base & por_fecha.get(fecha + timedelta(days=d), _VACIO) for d in range(-self.dias, self.dias + 1)))

    def con_texto_cerca(self, sentido, importe, texto, fecha):
        return self._en_ventana(sentido, importe, fecha, self._por_texto.get((sentido, importe, texto), _VACIO))

    def de_las_claves(self, sentido, importe, fecha, claves):
        return self._en_ventana(sentido, importe, fecha, set().union(*(self._por_clave.get((sentido, importe) + clave, _VACIO) for clave in claves)))

    def con_otro_importe(self, fila, importacion_id):
        parecidos = self._de_otro_importe.get(fila.rastreo, ())
        return any(i != fila.importe and importacion != importacion_id and abs((f - fila.fecha).days) <= self.dias for i, f, importacion in parecidos)


def _base(grupo):
    return (grupo.raiz.sentido, grupo.raiz.importe)


def _datos_de(movimiento):
    return {"fecha": movimiento.fecha, "importe": movimiento.importe, "sentido": movimiento.sentido, "rastreo": movimiento.rastreo}


def _cuentas_con_la_clabe(cuenta_id):
    clabe = CuentaBancaria.objects.filter(pk=cuenta_id).values_list("clabe", flat=True).first()
    return list(CuentaBancaria.objects.filter(clabe=clabe).values_list("pk", flat=True)) if clabe else [cuenta_id]


def cargar(cuenta_id, filas):
    filas = [_fila(f) for f in filas]
    if not filas:
        return Candidatos([], {}, ventana(), {cuenta_id})
    claves = {(f.sentido, f.importe) for f in filas}
    rastreos = {f.rastreo for f in filas} - {""}
    cerca = {f.fecha + timedelta(days=k) for f in filas for k in range(-MAXIMO_VENTANA, MAXIMO_VENTANA + 1)}
    importes = [f.importe for f in filas]
    por_fecha = Q(fecha__range=(min(cerca), max(cerca)))
    por_rastreo = ~Q(rastreo="") & Q(importe__range=(min(importes), max(importes)))
    vistos = MovimientoBancario.objects.filter(por_fecha | por_rastreo).values_list("pk", "mismo_que_id", "sentido", "importe", "fecha", "rastreo", "importacion_id")
    ids, de_otro_importe = set(), defaultdict(list)
    for pk, raiz, sentido, importe, fecha, rastreo, importacion_id in vistos:
        rastreo = _rastreo(rastreo)
        if (sentido, importe) in claves and (fecha in cerca or rastreo in rastreos):
            ids.add(raiz or pk)
        if rastreo in rastreos and fecha in cerca:
            de_otro_importe[rastreo].append((importe, fecha, importacion_id))
    return Candidatos(_armar(ids), de_otro_importe, ventana(), set(_cuentas_con_la_clabe(cuenta_id)))


def de_movimiento(movimiento):
    return cargar(movimiento.cuenta_id, [_datos_de(movimiento)])


def grupo_de(raiz):
    return _armar({raiz.pk})[0]


def _liga_por_texto(grupo, fila, via, titular):
    return via not in grupo.vias and grupo.comparar(fila.rastreo) == SIN and grupo.de_la_raiz(titular)


def _ligan_por_texto(candidatos, fila, via, titular, filas_iguales):
    if via[0] or titular is None or filas_iguales != 1 or not any(fila.texto):
        return set()
    return {g for g in candidatos.con_texto_el_mismo_dia(fila) if g.raiz.cuenta_id in candidatos.cuentas_propias and _liga_por_texto(g, fila, via, titular)}


def buscar_el_mismo(candidatos, datos, via, importacion_id=None, titular=None, filas_iguales=1):
    """Devuelve (grupo al que se liga, es dudoso, raíz más antigua con la que se parece)."""
    fila = _fila(datos)
    iguales = candidatos.con_rastreo(fila) if fila.rastreo else _VACIO
    con_rastreo = {g for g in iguales if g.raiz.cuenta_id in candidatos.cuentas_propias and via not in g.vias}
    en_plazo = {g for g in con_rastreo if g.a_menos_de(fila.fecha, MAXIMO_VENTANA)}
    ligan = en_plazo or _ligan_por_texto(candidatos, fila, via, titular, filas_iguales)
    posibles = ligan | (con_rastreo - en_plazo) | (iguales - con_rastreo)
    if len(posibles) == 1 and ligan:
        return next(iter(ligan)), False, None
    if posibles:
        return None, True, min(posibles, key=lambda g: g.raiz.pk).raiz
    return None, candidatos.con_otro_importe(fila, importacion_id), None


def parecido_sin_titular(movimiento, via, candidatos=None):
    candidatos = candidatos or de_movimiento(movimiento)
    texto = _texto(movimiento.referencia, movimiento.concepto)
    iguales = [g for g in candidatos.con_texto_cerca(movimiento.sentido, movimiento.importe, texto, movimiento.fecha) if via not in g.vias]
    return iguales[0].raiz if len(iguales) == 1 else None


def _se_parece(grupo, movimiento, titular, dias):
    if grupo.raiz.pk in (movimiento.pk, movimiento.mismo_que_id) or movimiento.importacion_id in grupo.importaciones:
        return False
    if not grupo.a_menos_de(movimiento.fecha, dias) or grupo.comparar(_rastreo(movimiento.rastreo)) == DISTINTO:
        return False
    return grupo.de_la_familia(titular) or grupo.misma_cuenta(_digitos(movimiento.cuenta_pagador))


def parecido(movimiento, titular, candidatos=None):
    candidatos = candidatos or de_movimiento(movimiento)
    claves = _claves_de_titular(titular) | _claves_de_cuenta(_digitos(movimiento.cuenta_pagador))
    cercanos = candidatos.de_las_claves(movimiento.sentido, movimiento.importe, movimiento.fecha, claves)
    parecidos = [g for g in cercanos if _se_parece(g, movimiento, titular, candidatos.dias)]
    return min(parecidos, key=lambda g: g.raiz.pk).raiz if parecidos else None
