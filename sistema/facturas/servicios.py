from django.db import IntegrityError, transaction
from django.utils import timezone

from auditoria.servicios import diferencias, registrar
from configuracion.models import Parametro, parametro
from titulares.models import Familia

from . import perfiles
from .models import NIVELES, DatoEscolar, NivelEscolar, PerfilFiscal, SolicitudFactura

CAMPOS_PERFIL = ("rfc", "nombre", "codigo_postal", "regimen", "uso", "correo")


class ErrorFactura(ValueError):
    pass


def activas():
    return bool(parametro("facturas_activas"))


def con_colegiaturas():
    return bool(parametro("facturas_colegiaturas"))


def disponibles_para(usuario):
    return activas() and usuario.tiene_permiso("hacer_facturas")


def niveles():
    if NivelEscolar.objects.count() < len(NIVELES):
        presentes = set(NivelEscolar.objects.values_list("nombre", flat=True))
        NivelEscolar.objects.bulk_create([NivelEscolar(nombre=nombre) for nombre in NIVELES if nombre not in presentes])
    return NivelEscolar.objects.all()


def dueno_de(titular):
    return titular.familia if titular.familia_id else titular


def _dueno(dueno):
    return {"familia": dueno} if isinstance(dueno, Familia) else {"titular": dueno}


def guardar_perfil(dueno, datos, usuario, request=None):
    with transaction.atomic():
        perfil = PerfilFiscal.objects.filter(**_dueno(dueno)).first()
        nuevos = {campo: datos[campo] for campo in CAMPOS_PERFIL}
        cambios = [campo for campo in CAMPOS_PERFIL if perfil is None or getattr(perfil, campo) != nuevos[campo]]
        if perfil is None:
            perfil = PerfilFiscal(**_dueno(dueno))
        for campo, valor in nuevos.items():
            setattr(perfil, campo, valor)
        perfil.actualizado_por = usuario
        perfil.save()
        registrar(
            "perfil_fiscal_guardado",
            usuario=usuario,
            objeto=perfil,
            datos={"de": "familia" if isinstance(dueno, Familia) else "titular", "rfc_final": perfil.rfc[-3:], "campos": cambios},
            request=request,
        )
    return perfil


def guardar_dato_escolar(titular, curp, nivel, usuario, request=None):
    if not curp and nivel is None:
        return None
    previo = DatoEscolar.objects.filter(titular=titular).first()
    cambios = [campo for campo, igual in (("curp", previo and previo.curp == curp), ("nivel", previo and previo.nivel_id == (nivel.pk if nivel else None))) if not igual]
    if not cambios:
        return previo
    with transaction.atomic():
        dato, _ = DatoEscolar.objects.update_or_create(titular=titular, defaults={"curp": curp, "nivel": nivel})
        registrar("dato_escolar_guardado", usuario=usuario, objeto=dato, titular=titular.pk, datos={"curp_final": curp[-3:], "nivel": nivel.nombre if nivel else "", "campos": cambios}, request=request)
    return dato


def guardar_datos_de_titular(titular, datos, usuario, request=None):
    perfil = None
    with transaction.atomic():
        if "rfc" in datos:
            perfil = guardar_perfil(dueno_de(titular), datos, usuario, request)
        if "curp" in datos:
            guardar_dato_escolar(titular, datos["curp"], datos["nivel"], usuario, request)
    return perfil


def usar_datos_propios(titular, usuario, request=None):
    propio = perfiles.propio_sin_uso(titular)
    if propio is None:
        raise ErrorFactura("No hay datos fiscales propios que usar.")
    return guardar_perfil(titular.familia, {campo: getattr(propio, campo) for campo in CAMPOS_PERFIL}, usuario, request)


def _revisar_recibo(recibo):
    if perfiles.revertido(recibo):
        raise ErrorFactura("Este recibo se canceló: ya no se puede facturar.")
    motivo = perfiles.motivo_sin_factura(recibo)
    if motivo:
        raise ErrorFactura(motivo)


def pedir(recibo, perfil, usuario, request=None):
    _revisar_recibo(recibo)
    return _pedir(recibo, perfil, usuario, request)


def _pedir(recibo, perfil, usuario, request):
    with transaction.atomic():
        solicitud, creada = SolicitudFactura.objects.get_or_create(recibo=recibo, defaults={"perfil": perfil, "pedida_por": usuario})
        if creada:
            registrar("factura_pedida", usuario=usuario, objeto=solicitud, titular=recibo.pago.titular_id, datos={"recibo": str(recibo)}, request=request)
    return solicitud


def _copia(perfil, recibo, sin_datos_escolares):
    copia = {campo: getattr(perfil, campo) for campo in CAMPOS_PERFIL}
    dato = None if sin_datos_escolares else perfiles.dato_escolar(recibo.pago.titular)
    copia.update(
        curp=dato.curp if dato else "",
        nivel=dato.nivel.nombre if dato and dato.nivel else "",
        rvoe=dato.nivel.rvoe if dato and dato.nivel else "",
        sin_datos_escolares=sin_datos_escolares,
    )
    return copia


def marcar(recibo, perfil, folio, usuario, sin_datos_escolares=False, request=None):
    _revisar_recibo(recibo)
    sin_datos_escolares = bool(sin_datos_escolares) and con_colegiaturas()
    faltas = perfiles.faltantes(perfil, recibo, con_colegiaturas() and not sin_datos_escolares)
    if faltas:
        raise ErrorFactura(faltas[0].mensaje)
    try:
        with transaction.atomic():
            solicitud = _pedir(recibo, perfil, usuario, request)
            cambiadas = SolicitudFactura.objects.filter(pk=solicitud.pk, estado=SolicitudFactura.PENDIENTE).update(
                perfil=perfil,
                estado=SolicitudFactura.FACTURADA,
                folio_fiscal=folio,
                datos=_copia(perfil, recibo, sin_datos_escolares),
                facturada_por=usuario,
                facturada_en=timezone.now(),
            )
            if not cambiadas:
                raise ErrorFactura("Este recibo ya estaba marcado como facturado.")
            registrar("factura_marcada", usuario=usuario, objeto=solicitud, titular=recibo.pago.titular_id, datos={"recibo": str(recibo), "folio_final": folio[-4:]}, request=request)
    except IntegrityError:
        raise ErrorFactura("Ese folio fiscal ya está anotado en otro recibo.")
    return SolicitudFactura.objects.get(pk=solicitud.pk)


def deshacer(solicitud, usuario, request=None):
    with transaction.atomic():
        cambiadas = SolicitudFactura.objects.filter(pk=solicitud.pk, estado=SolicitudFactura.FACTURADA).update(
            estado=SolicitudFactura.PENDIENTE, folio_fiscal="", datos={}, facturada_por=None, facturada_en=None
        )
        if cambiadas:
            registrar("factura_desmarcada", usuario=usuario, objeto=solicitud, titular=solicitud.recibo.pago.titular_id, datos={"recibo": str(solicitud.recibo)}, request=request)
    return bool(cambiadas)


def configurar(valores, rvoe_por_nivel, usuario, request=None):
    antes = {"facturas_programa": parametro("facturas_programa"), "facturas_colegiaturas": str(parametro("facturas_colegiaturas")), **{f"rvoe {nivel.nombre}": nivel.rvoe for nivel in rvoe_por_nivel}}
    despues = {**valores, **{f"rvoe {nivel.nombre}": rvoe for nivel, rvoe in rvoe_por_nivel.items()}}
    with transaction.atomic():
        for clave, valor in valores.items():
            Parametro.objects.update_or_create(clave=clave, defaults={"valor": valor})
        for nivel, rvoe in rvoe_por_nivel.items():
            NivelEscolar.objects.filter(pk=nivel.pk).update(rvoe=rvoe)
        registrar("facturas_configuradas", usuario=usuario, datos={"cambios": diferencias(antes, despues)}, request=request)
