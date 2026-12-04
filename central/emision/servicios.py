import hashlib
import re
import secrets
from datetime import datetime, time, timedelta, timezone

from django.db import transaction
from django.db.models import F
from nucleo import licencia

from . import ajustes, control, llave, reloj
from .models import Bitacora, CodigoActivacion, Instalacion, Negocio

ALFABETO = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
LARGO_CODIGO = 20
GRUPO_CODIGO = 5
PATRON_CODIGO = re.compile(f"[{ALFABETO}]{{{LARGO_CODIGO}}}")


def anotar(accion, negocio=None, origen="", **datos):
    Bitacora.objects.create(
        momento=reloj.ahora(),
        accion=accion,
        negocio=negocio,
        origen=origen,
        datos=datos,
    )


def normalizar(codigo):
    return codigo.upper().replace("-", "").replace(" ", "")


def resumen_de(codigo):
    return hashlib.sha256(normalizar(codigo).encode("utf-8")).hexdigest()


def codigo_valido(codigo):
    return codigo.isascii() and PATRON_CODIGO.fullmatch(normalizar(codigo)) is not None


def pago_al_corriente(negocio):
    return (
        negocio.pagado_hasta is not None
        and negocio.pagado_hasta >= reloj.ahora().astimezone(timezone.utc).date()
    )


def _equipos_validos(texto):
    maximo = ajustes.valor("equipos_maximo")
    mensaje = f"Las computadoras por negocio van de 1 a {maximo}."
    if not isinstance(texto, str) or not texto.isascii() or not texto.isdigit():
        raise ValueError(mensaje)
    if not 1 <= int(texto) <= maximo:
        raise ValueError(mensaje)
    return int(texto)


def crear_negocio(
    nombre, contacto="", plan="base", modulos=(), instalaciones=1, equipos=None
):
    if instalaciones < 1:
        raise ValueError("Un negocio necesita al menos una instalación permitida.")
    equipos = (
        ajustes.valor("equipos_base")
        if equipos is None
        else _equipos_validos(str(equipos))
    )
    with transaction.atomic():
        negocio = Negocio.objects.create(
            nombre=nombre,
            contacto=contacto,
            plan=plan,
            modulos=list(modulos),
            instalaciones_permitidas=instalaciones,
            equipos_permitidos=equipos,
        )
        anotar("negocio_creado", negocio)
    return negocio


CAMPOS_EDITABLES = {
    "cupo": "instalaciones_permitidas",
    "nombre": "nombre",
    "contacto": "contacto",
    "plan": "plan",
    "equipos": "equipos_permitidos",
}


def _valor_de(negocio, campo, texto):
    if campo == "cupo":
        try:
            cupo = int(texto)
        except ValueError:
            raise ValueError("El cupo es un número entero, por ejemplo 3.")
        en_uso = Instalacion.objects.filter(negocio=negocio, revocada=False).count()
        if cupo < max(en_uso, 1):
            raise ValueError(
                f"El cupo no puede quedar en {cupo}: tiene {en_uso} equipos en uso. Cancela alguno primero."
            )
        return cupo
    if campo == "equipos":
        return _equipos_validos(texto)
    texto = texto.strip()
    largo = Negocio._meta.get_field(CAMPOS_EDITABLES[campo]).max_length
    if campo in ("nombre", "plan") and not texto:
        raise ValueError(f"El {campo} no puede quedar vacío.")
    if len(texto) > largo:
        raise ValueError(f"El {campo} admite hasta {largo} caracteres.")
    if (
        campo == "nombre"
        and Negocio.objects.filter(nombre__iexact=texto).exclude(pk=negocio.pk).exists()
    ):
        raise ValueError("Ya hay otro negocio con ese nombre.")
    return texto


def editar_negocio(negocio, campo, texto):
    atributo = CAMPOS_EDITABLES[campo]
    with transaction.atomic():
        negocio = Negocio.objects.select_for_update().get(pk=negocio.pk)
        valor = _valor_de(negocio, campo, texto)
        antes = getattr(negocio, atributo)
        Negocio.objects.filter(pk=negocio.pk).update(**{atributo: valor})
        anotar("negocio_editado", negocio, campo=campo, antes=antes, despues=valor)
    return antes, valor


def crear_codigo(negocio):
    crudo = "".join(secrets.choice(ALFABETO) for _ in range(LARGO_CODIGO))
    vence = reloj.ahora() + timedelta(days=ajustes.valor("dias_codigo"))
    with transaction.atomic():
        CodigoActivacion.objects.create(
            negocio=negocio,
            resumen=resumen_de(crudo),
            cifrado=control.cifrar_codigo(crudo),
            vence=vence,
        )
        anotar("codigo_creado", negocio, vence=licencia.texto_de(vence))
    return "-".join(
        crudo[i : i + GRUPO_CODIGO] for i in range(0, LARGO_CODIGO, GRUPO_CODIGO)
    )


def registrar_pago(negocio, hasta):
    with transaction.atomic():
        Negocio.objects.filter(pk=negocio.pk).update(pagado_hasta=hasta)
        negocio.pagado_hasta = hasta
        anotar("pago_registrado", negocio, hasta=hasta.isoformat())


class TopeDeInstalaciones(Exception):
    pass


def _devolver_instalacion(negocio, huella):
    instalacion = Instalacion.objects.filter(negocio=negocio, huella=huella).first()
    if instalacion is None:
        raise LookupError("Ese negocio no tiene una instalación con esa huella.")
    activas = Instalacion.objects.filter(negocio=negocio, revocada=False).count()
    if instalacion.revocada and activas >= negocio.instalaciones_permitidas:
        raise TopeDeInstalaciones(
            "El negocio ya tiene todos los equipos que puede activar."
        )
    Instalacion.objects.filter(pk=instalacion.pk).update(revocada=False)


def revocar(negocio, huella=None, deshacer=False):
    with transaction.atomic():
        if huella is None:
            Negocio.objects.filter(pk=negocio.pk).update(revocado=not deshacer)
            negocio.revocado = not deshacer
        elif deshacer:
            _devolver_instalacion(negocio, huella)
        elif not Instalacion.objects.filter(negocio=negocio, huella=huella).update(
            revocada=True
        ):
            raise LookupError("Ese negocio no tiene una instalación con esa huella.")
        anotar(
            "revocacion_deshecha" if deshacer else "revocacion",
            negocio,
            instalacion=huella or "",
        )


def _vencimiento(negocio, emitida):
    vence = emitida + timedelta(days=ajustes.valor("dias_vigencia"))
    if negocio.pagado_hasta is None:
        return vence
    return min(
        vence,
        datetime.combine(negocio.pagado_hasta, time(23, 59, 59), tzinfo=timezone.utc),
    )


def _modulos_de(negocio):
    propios = [
        m
        for m in negocio.modulos
        if not (isinstance(m, str) and m.startswith(licencia.PREFIJO_EQUIPOS))
    ]
    return [*propios, licencia.modulo_de_equipos(negocio.equipos_permitidos)]


def emitir(instalacion):
    negocio = instalacion.negocio
    emitida = reloj.ahora().replace(microsecond=0)
    with transaction.atomic():
        Instalacion.objects.filter(pk=instalacion.pk).update(serie=F("serie") + 1)
        instalacion.refresh_from_db(fields=["serie"])
        carga = {
            "formato": licencia.FORMATO,
            "producto": licencia.PRODUCTO,
            "tipo": "licencia",
            "negocio": str(negocio.pk),
            "instalacion": instalacion.huella,
            "plan": negocio.plan,
            "modulos": _modulos_de(negocio),
            "serie": instalacion.serie,
            "emitida": licencia.texto_de(emitida),
            "vence": licencia.texto_de(_vencimiento(negocio, emitida)),
            "dias_gracia": ajustes.valor("dias_gracia"),
        }
        anotar(
            "licencia_emitida",
            negocio,
            instalacion=instalacion.huella,
            serie=instalacion.serie,
            vence=carga["vence"],
        )
    return licencia.firmar(carga, llave.privada())


def revocacion_de(instalacion):
    carga = {
        "formato": licencia.FORMATO,
        "producto": licencia.PRODUCTO,
        "tipo": "revocacion",
        "negocio": str(instalacion.negocio_id),
        "instalacion": instalacion.huella,
        "emitida": licencia.texto_de(reloj.ahora()),
    }
    return licencia.firmar(carga, llave.privada())


def acuse_de(huella, sello):
    carga = {
        "formato": licencia.FORMATO,
        "producto": licencia.PRODUCTO,
        "tipo": "acuse",
        "instalacion": huella,
        "sello": sello,
        "hora": licencia.texto_de(reloj.ahora()),
    }
    return licencia.firmar(carga, llave.privada())
