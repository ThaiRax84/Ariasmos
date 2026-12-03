import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from . import cep

APLICAR = "aplicar"
YA_REGISTRADO = "ya_registrado"
RECHAZAR = "rechazar"
REINTENTAR = "reintentar"
POR_REVISAR = "por_revisar"
REVISAR_DATOS = "revisar_datos"
DESCARTAR = "descartar"
REVERTIR = "revertir"
SIN_CAMBIO = "sin_cambio"

PLAN = (timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
TEMPORALES = {"limite_local", "exceso_consultas", "captcha", "red", "servidor", "http", "tiempo", "respuesta_grande", "formato"}
A_LA_FAMILIA = {
    YA_REGISTRADO: "Ese pago ya se había registrado. No necesitas hacer nada más.",
    REINTENTAR: "Recibimos tu aviso. Tu transferencia todavía no se refleja; la volveremos a comprobar en unos minutos.",
    POR_REVISAR: "Recibimos tu aviso. Recepción lo revisará y te confirmaremos cuando se registre.",
    REVISAR_DATOS: "No pudimos comprobar la transferencia con esos datos. ¿Puedes revisar la clave de rastreo, el monto, la fecha y el banco desde el que enviaste?",
    RECHAZAR: "No pudimos comprobar que la transferencia haya llegado a nuestra cuenta. Revisa a qué cuenta la enviaste.",
    DESCARTAR: "Tu transferencia no se completó: el banco la devolvió o la canceló. Revisa con tu banco.",
}
REGISTRADO = "Tu pago de {monto} se registró. ¡Gracias!"
TOLERANCIA_FUTURO = timedelta(minutes=5)


@dataclass(frozen=True)
class Paso:
    accion: str
    motivo: str = ""
    cuando: datetime = None
    intento: int = 0
    monto: int = None
    notas: tuple = ()

    @property
    def para_familia(self):
        return A_LA_FAMILIA.get(self.accion, "")


@dataclass(frozen=True)
class Contexto:
    cuentas_negocio: tuple
    aviso_en: datetime
    ahora: datetime
    nuevas_hechas: int = 0
    plan: tuple = PLAN
    monto_declarado: int = None
    ya_registrada: Callable = None


def pesos(centavos):
    return f"${centavos // 100:,}.{centavos % 100:02d}"


def normalizar_clave(clave):
    return re.sub(r"\s+", "", str(clave or "")).upper()


def antes_de_consultar(clave, ya_registrada):
    normal = normalizar_clave(clave)
    if normal and ya_registrada(normal):
        return Paso(YA_REGISTRADO, f"La clave de rastreo {normal} ya se registró antes.")
    return None


def proxima_consulta(aviso_en, nuevas_hechas, ahora, plan=PLAN):
    for indice in range(max(nuevas_hechas, 0), len(plan)):
        momento = aviso_en + plan[indice]
        if momento > ahora:
            return indice + 1, momento
    return None


def _esperar(contexto, motivo):
    siguiente = proxima_consulta(contexto.aviso_en, contexto.nuevas_hechas, contexto.ahora, contexto.plan)
    if siguiente is None:
        return Paso(POR_REVISAR, f"{motivo} Ya se intentó comprobar las veces previstas: queda para recepción.")
    intento, cuando = siguiente
    return Paso(REINTENTAR, f"{motivo} Se volverá a comprobar a las {cuando:%H:%M}.", cuando, intento)


def _digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def _confirmado(resultado, contexto):
    clave = normalizar_clave(resultado.clave_rastreo)
    if not clave:
        return Paso(POR_REVISAR, "La comprobación no trajo clave de rastreo.")
    if contexto.ya_registrada is not None and contexto.ya_registrada(clave):
        return Paso(YA_REGISTRADO, f"La clave de rastreo {clave} ya se registró antes.")
    cuenta = _digitos(resultado.beneficiario.cuenta if resultado.beneficiario else "")
    if cuenta not in {_digitos(c) for c in contexto.cuentas_negocio}:
        return Paso(RECHAZAR, "La transferencia llegó a una cuenta que no es del negocio.")
    if resultado.abono is not None and resultado.abono > contexto.ahora + TOLERANCIA_FUTURO:
        return Paso(POR_REVISAR, "La fecha del abono es posterior a hoy: revisa la transferencia.")
    notas = ()
    if contexto.monto_declarado is not None and contexto.monto_declarado != resultado.monto:
        notas = (f"El comprobante decía {pesos(contexto.monto_declarado)}; se comprobó {pesos(resultado.monto)} y se registra esa cantidad.",)
    return Paso(APLICAR, f"Transferencia comprobada por {pesos(resultado.monto)}.", monto=resultado.monto, notas=notas)


def _no_disponible(resultado, contexto):
    motivo = resultado.motivo
    if motivo.startswith("datos_invalidos") or motivo in ("datos_rechazados", "varios_pagos"):
        return Paso(REVISAR_DATOS, "Con esos datos no se puede comprobar la transferencia; pide la clave de rastreo, el monto, la fecha y el banco.")
    if motivo == "mismo_banco":
        return Paso(POR_REVISAR, "Viene del mismo banco que la cuenta del negocio: no se puede comprobar en línea; revísala en el estado de cuenta.")
    if motivo in TEMPORALES:
        return _esperar(contexto, "No se pudo comprobar en este momento.")
    return Paso(POR_REVISAR, "La comprobación dio datos que no coinciden con la transferencia: revísala.")


def tras_consulta(resultado, contexto):
    if resultado.estado == cep.CONFIRMADO:
        return _confirmado(resultado, contexto)
    if resultado.estado == cep.PENDIENTE:
        return _esperar(contexto, "La transferencia existe pero todavía no se refleja en la cuenta.")
    if resultado.estado in (cep.DEVUELTO, cep.CANCELADO):
        return Paso(DESCARTAR, "La transferencia fue devuelta o cancelada: no se registra.")
    if resultado.estado == cep.NO_ENCONTRADO:
        return Paso(REVISAR_DATOS, "No hay una transferencia con esos datos: revisa clave de rastreo, monto, fecha y banco.")
    return _no_disponible(resultado, contexto)


def tras_reverificacion(resultado):
    if resultado.estado == cep.DEVUELTO:
        return Paso(REVERTIR, "La transferencia ya registrada fue devuelta al banco que la envió: se revierte el pago.")
    if resultado.estado in (cep.CANCELADO, cep.NO_ENCONTRADO):
        return Paso(POR_REVISAR, "La transferencia ya registrada ya no se puede comprobar: revísala.")
    return Paso(SIN_CAMBIO)


def retenciones(monto, activo, adeudo, *, abono=None, hoy=None, tope_pago=None, retener_excedente=True, tope_dia=None, usado_hoy=0):
    motivos = []
    if not activo:
        motivos.append("titular_inactivo")
    if tope_pago and monto > tope_pago:
        motivos.append("tope_pago")
    if abono is not None and hoy is not None and abono.date() > hoy:
        motivos.append("fecha_futura")
    if retener_excedente and monto > adeudo:
        motivos.append("excede_adeudo")
    if tope_dia is not None and not (monto > 0 and usado_hoy + monto <= tope_dia):
        motivos.append("tope_dia")
    return motivos
