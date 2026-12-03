from dataclasses import dataclass
from typing import Callable

from nucleo import identificacion, matricula as generador, reparto

ALTA = "alta"
MEDIA = "media"
NINGUNA = "ninguna"

POR_REFERENCIA = "referencia"
POR_CONCEPTO = "concepto"
POR_CUENTA = "cuenta"
POR_PARECIDA = "parecida"
VARIAS = "varias_matriculas"
CONTRADICCION = "cuenta_de_otra_familia"
SIN_EVIDENCIA = "sin_evidencia"

AUTOMATICA = "automatica"
RECEPCION = "recepcion"


@dataclass(frozen=True)
class Alumno:
    id: int
    matricula: str
    nombre: str
    familia: int = None
    activo: bool = True


@dataclass(frozen=True)
class Regla:
    cuenta: str
    titular: int = None
    familia: int = None
    confirmaciones: int = 0


@dataclass(frozen=True)
class Datos:
    buscar: Callable
    por_id: Callable
    familia: Callable
    pendientes: Callable
    regla: Callable
    orden: tuple = reparto.ORDEN_POR_DEFECTO
    longitud: int = 7
    confirmaciones_confiable: int = 2
    aplicar_solo_por_pagador: bool = False


@dataclass(frozen=True)
class Emparejamiento:
    certeza: str
    evidencia: str
    motivo: str
    alumno: Alumno = None
    alternativas: tuple = ()
    partes: tuple = ()
    saldo_a_favor: int = 0
    coincide_importe: bool = False

    @property
    def aplicar(self):
        return self.certeza == ALTA


def datos_en_memoria(alumnos, reglas=(), pendientes=(), **ajustes):
    por_matricula = {a.matricula: a for a in alumnos}
    por_id = {a.id: a for a in alumnos}
    por_cuenta = {r.cuenta: r for r in reglas}
    lista = list(pendientes)
    return Datos(
        buscar=por_matricula.get, por_id=por_id.get, familia=lambda f: [a for a in alumnos if f is not None and a.familia == f],
        pendientes=lambda ids: [p for p in lista if p.titular in set(ids)], regla=por_cuenta.get, **ajustes,
    )


def miembros(alumno, datos):
    return datos.familia(alumno.familia) if alumno.familia is not None else [alumno]


def _familia_de(alumno):
    return ("familia", alumno.familia) if alumno.familia is not None else ("solo", alumno.id)


def repartir(monto, alumno, datos):
    ids = [m.id for m in miembros(alumno, datos)] or [alumno.id]
    pendientes = datos.pendientes(ids)
    if not pendientes:
        return (), monto
    partes, resto = reparto.repartir(monto, pendientes, alumno.id, ids, datos.orden)
    return tuple(partes), resto


def coincide_importe(monto, alumno, datos):
    ids = [m.id for m in miembros(alumno, datos)] or [alumno.id]
    pendientes = datos.pendientes(ids)
    total = sum(p.saldo for p in pendientes)
    if total <= 0:
        return False
    partes, _ = reparto.repartir(total, pendientes, alumno.id, ids, datos.orden)
    return identificacion.coincide_importe(monto, [p.importe for p in partes])


def de_referencia(referencia, datos):
    numero = "".join(c for c in str(referencia or "") if c.isascii() and c.isdigit()).lstrip("0")
    if datos.longitud > 7 or not generador.es_valida(numero, datos.longitud):
        return None
    return datos.buscar(numero)


def del_concepto(concepto, datos):
    validas = generador.extraer_candidatas(concepto or "", datos.longitud)
    aisladas, incrustadas = [], []
    for numero in validas:
        alumno = datos.buscar(numero)
        if alumno is not None:
            (aisladas if identificacion.esta_aislada(numero, concepto) else incrustadas).append(alumno)
    return aisladas, incrustadas


def _unicos(alumnos):
    vistos, lista = set(), []
    for alumno in alumnos:
        if alumno is not None and alumno.id not in vistos:
            vistos.add(alumno.id)
            lista.append(alumno)
    return lista


def objetivo_de_regla(regla, datos):
    if regla is None:
        return None, []
    titular = datos.por_id(regla.titular) if regla.titular is not None else None
    if titular is not None:
        return titular, [titular]
    familia = datos.familia(regla.familia) if regla.familia is not None else []
    con_saldo = [a for a in familia if datos.pendientes([a.id])]
    return (con_saldo[0] if len(con_saldo) == 1 else None), familia


def _resultado(certeza, evidencia, motivo, alumno, monto, datos, alternativas=()):
    if alumno is None:
        return Emparejamiento(certeza, evidencia, motivo, alternativas=tuple(alternativas))
    partes, resto = repartir(monto, alumno, datos)
    return Emparejamiento(certeza, evidencia, motivo, alumno, tuple(alternativas), partes, resto, coincide_importe(monto, alumno, datos))


def _cuenta_corta(cuenta):
    return f"•••• {cuenta[-4:]}" if cuenta else ""


def _por_matricula(fuente, alumno, referencia, regla_alumno, regla_familia, monto, datos):
    ajenos = [a for a in regla_familia if _familia_de(a) != _familia_de(alumno)]
    if regla_alumno is not None and _familia_de(regla_alumno) != _familia_de(alumno) or (regla_alumno is None and regla_familia and ajenos):
        otro = regla_alumno or ajenos[0]
        motivo = f"Trae la {{matricula_min}} de {alumno.nombre}, pero esa cuenta antes pagó por {otro.nombre}: revisa a quién corresponde."
        return _resultado(MEDIA, CONTRADICCION, motivo, alumno, monto, datos, [otro])
    if fuente == POR_REFERENCIA:
        motivo = f"La referencia {referencia} es la {{matricula_min}} de {alumno.nombre}."
    else:
        motivo = f"El concepto trae la {{matricula_min}} {alumno.matricula} de {alumno.nombre}."
    return _resultado(ALTA, fuente, motivo, alumno, monto, datos)


def _varias(fuertes, monto, datos):
    principal, otros = fuertes[0], fuertes[1:]
    misma = all(_familia_de(o) == _familia_de(principal) for o in otros)
    nombres = ", ".join(a.nombre for a in fuertes)
    detalle = "son de la misma {familia_min}" if misma else "no son de la misma {familia_min}"
    motivo = f"La transferencia trae más de una {{matricula_min}} ({nombres}); {detalle}. Revisa a quién se aplica."
    return _resultado(MEDIA, VARIAS, motivo, principal, monto, datos, otros)


def _por_cuenta(cuenta, regla, alumno, familia, monto, datos):
    confiable = regla.confirmaciones >= datos.confirmaciones_confiable
    if alumno is None:
        nombres = ", ".join(a.nombre for a in familia)
        motivo = f"La cuenta {_cuenta_corta(cuenta)} ya pagó antes por la {{familia_min}} de {nombres}: elige a quién se aplica."
        return _resultado(MEDIA, POR_CUENTA, motivo, familia[0] if familia else None, monto, datos, familia[1:])
    motivo = f"La cuenta {_cuenta_corta(cuenta)} ya pagó antes por {alumno.nombre} ({regla.confirmaciones} {'vez' if regla.confirmaciones == 1 else 'veces'})."
    seguro = confiable and datos.aplicar_solo_por_pagador and coincide_importe(monto, alumno, datos)
    return _resultado(ALTA if seguro else MEDIA, POR_CUENTA, motivo, alumno, monto, datos)


def _parecidas(referencia, concepto, incrustadas, monto, datos):
    cercanas = identificacion.cercanas(referencia, concepto, lambda m: datos.buscar(m) is not None, datos.longitud)
    candidatas = _unicos(incrustadas + [datos.buscar(m) for m in cercanas])
    if not candidatas:
        return None
    motivo = f"No trae una {{matricula_min}} exacta; se parece a la de {candidatas[0].nombre}. Revisa antes de aplicar."
    return _resultado(MEDIA, POR_PARECIDA, motivo, candidatas[0], monto, datos, candidatas[1:])


def emparejar(monto, referencia, concepto, cuenta_ordenante, datos):
    por_referencia = de_referencia(referencia, datos)
    aisladas, incrustadas = del_concepto(concepto, datos)
    fuertes = _unicos([por_referencia] + aisladas)
    regla = datos.regla(cuenta_ordenante) if cuenta_ordenante else None
    regla_alumno, regla_familia = objetivo_de_regla(regla, datos)
    if len(fuertes) > 1:
        return _varias(fuertes, monto, datos)
    if fuertes:
        fuente = POR_REFERENCIA if por_referencia is not None else POR_CONCEPTO
        return _por_matricula(fuente, fuertes[0], referencia, regla_alumno, regla_familia, monto, datos)
    if regla is not None and (regla_alumno is not None or regla_familia):
        return _por_cuenta(cuenta_ordenante, regla, regla_alumno, regla_familia, monto, datos)
    parecida = _parecidas(referencia, concepto, incrustadas, monto, datos)
    if parecida is not None:
        return parecida
    motivo = "No trae una {matricula_min} válida y la cuenta que pagó no se conoce: queda por revisar."
    return Emparejamiento(NINGUNA, SIN_EVIDENCIA, motivo)


def aprender(regla, cuenta_ordenante, alumno, emparejamiento, como):
    if not cuenta_ordenante or alumno is None or como not in (AUTOMATICA, RECEPCION):
        return None
    if como == AUTOMATICA and not (emparejamiento.aplicar and emparejamiento.evidencia in (POR_REFERENCIA, POR_CONCEPTO)):
        return None
    if regla is not None and regla.titular == alumno.id:
        return Regla(cuenta_ordenante, alumno.id, alumno.familia, regla.confirmaciones + 1)
    if regla is not None and alumno.familia is not None and regla.familia == alumno.familia:
        return Regla(cuenta_ordenante, alumno.id, alumno.familia, regla.confirmaciones + 1)
    return Regla(cuenta_ordenante, alumno.id, alumno.familia, 1)
