from django.core.exceptions import ObjectDoesNotExist

from configuracion.models import con_vocabulario, parametro

from .models import PerfilFiscal

BASICOS = (("rfc", "RFC"), ("nombre", "Nombre"), ("codigo_postal", "Código postal"), ("regimen", "Régimen"), ("uso", "Uso"))


class Falta(str):
    def __new__(cls, etiqueta, mensaje):
        falta = super().__new__(cls, etiqueta)
        falta.mensaje = mensaje
        return falta


def de(titular):
    if titular.familia_id:
        return PerfilFiscal.objects.filter(familia_id=titular.familia_id).first()
    return PerfilFiscal.objects.filter(titular_id=titular.pk).first()


def dato_escolar(titular):
    try:
        return titular.dato_escolar
    except ObjectDoesNotExist:
        return None


def revertido(recibo):
    return hasattr(recibo.pago, "reversion")


def faltantes(perfil, recibo, colegiaturas=None):
    if perfil is None:
        return [Falta("Datos fiscales", "Faltan los datos fiscales.")]
    faltas = [Falta(etiqueta, f"Falta {etiqueta.lower()}.") for campo, etiqueta in BASICOS if not getattr(perfil, campo)]
    if colegiaturas is None:
        colegiaturas = bool(parametro("facturas_colegiaturas"))
    return faltas + (_faltas_escolares(recibo.pago.titular) if colegiaturas else [])


def _faltas_escolares(titular):
    dato = dato_escolar(titular)
    faltas = []
    if dato is None or not dato.curp:
        faltas.append(Falta("CURP", con_vocabulario("Falta la CURP del {titular_min}.")))
    if dato is None or dato.nivel is None:
        faltas.append(Falta("Nivel", con_vocabulario("Falta el nivel del {titular_min}.")))
    elif not dato.nivel.rvoe:
        faltas.append(Falta(f"Clave RVOE de {dato.nivel.nombre}", f"Falta la clave RVOE de {dato.nivel.nombre}: captúrala en Facturas · Configuración."))
    return faltas

