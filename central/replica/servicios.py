import base64
import functools
import re
import struct
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from emision import ajustes, reloj
from emision.servicios import anotar
from emision.views import Denegado

from nucleo import licencia

from . import avisos, formato, turnos
from .models import Admitido, Archivo, Buzon, Enlace, Entrada, Foto

MEGA = 1024 * 1024
SIN_ENLACE = "Enlace: sin enlace"
FOTOS_GUARDADAS = 2
MAXIMO_RESPUESTA = 4 * 1024 * 1024
PATRON_ARCHIVO = re.compile(r"[0-9a-f]{64}")
PATRON_HEX32 = re.compile(r"[0-9a-f]{32}")


def _texto(datos):
    return base64.b64encode(bytes(datos)).decode()


def _entrada_valida(entrada):
    try:
        return formato.leer_encabezado(entrada)
    except formato.ErrorEntrada as error:
        raise Denegado(400, f"entrada_{error.motivo}") from error


def _hex(valor, patron, causa):
    if patron.fullmatch(valor) is None:
        raise Denegado(400, causa)


def admitido_de(instalacion):
    admitido = (
        Admitido.objects.select_related("enlace", "instalacion")
        .filter(instalacion=instalacion, enlace__negocio_id=instalacion.negocio_id)
        .first()
    )
    if admitido is None:
        raise Denegado(403, "no_admitida", instalacion.negocio)
    return admitido


def _admitidos(enlace):
    return Admitido.objects.filter(enlace=enlace).count()


def _exigir_lugar(enlace):
    if _admitidos(enlace) >= enlace.negocio.equipos_permitidos:
        raise Denegado(403, "sin_lugar", enlace.negocio)


def _partir_creacion(adjunto):
    if len(adjunto) < 4:
        raise Denegado(400, "adjunto_corto")
    (largo,) = struct.unpack(">I", adjunto[:4])
    if largo > len(adjunto) - 4:
        raise Denegado(400, "adjunto_largo")
    return adjunto[4 : 4 + largo], adjunto[4 + largo :]


def _validar_genesis(genesis, negocio):
    encabezado = _entrada_valida(genesis)
    if (
        encabezado.tipo != formato.GENESIS
        or encabezado.seq != 1
        or encabezado.previo != formato.PREVIO_INICIAL
        or encabezado.negocio != negocio.pk.bytes
    ):
        raise Denegado(400, "genesis_invalida", negocio)


def _validar_foto_inicial(foto, negocio):
    try:
        seq = formato.seq_de_foto(foto)
    except formato.ErrorEntrada as error:
        raise Denegado(400, f"foto_{error.motivo}", negocio) from error
    if seq != 1:
        raise Denegado(400, "foto_no_inicial", negocio)


def crear(instalacion, adjunto):
    negocio = instalacion.negocio
    genesis, foto = _partir_creacion(adjunto)
    _validar_genesis(genesis, negocio)
    _validar_foto_inicial(foto, negocio)
    with transaction.atomic():
        if Enlace.objects.filter(negocio=negocio).exists():
            raise Denegado(409, "ya_existe", negocio)
        enlace = Enlace.objects.create(
            negocio=negocio,
            cabeza_seq=1,
            cabeza_huella=formato.huella(genesis),
            total_bytes=len(genesis),
        )
        Entrada.objects.create(
            enlace=enlace, seq=1, huella=enlace.cabeza_huella, contenido=genesis
        )
        Foto.objects.create(enlace=enlace, seq=1, contenido=foto)
        Admitido.objects.create(enlace=enlace, instalacion=instalacion)
    return {"estado": "aceptada", "seq": 1}


def _cabeza_firme(enlace):
    return Enlace.objects.get(pk=enlace.pk)


def _estado_de(enlace, encabezado, huella):
    siguiente = encabezado.seq == enlace.cabeza_seq + 1
    if siguiente and encabezado.previo == bytes(enlace.cabeza_huella):
        return "aceptada"
    if 1 <= encabezado.seq <= enlace.cabeza_seq:
        guardada = (
            Entrada.objects.filter(enlace=enlace, seq=encabezado.seq)
            .values_list("huella", flat=True)
            .first()
        )
        if guardada is not None and bytes(guardada) == huella:
            return "ya_estaba"
    return "base_vieja"


def _guardar_entrada(enlace, encabezado, entrada, huella):
    Entrada.objects.create(
        enlace=enlace, seq=encabezado.seq, huella=huella, contenido=entrada
    )
    Enlace.objects.filter(pk=enlace.pk).update(
        cabeza_seq=encabezado.seq,
        cabeza_huella=huella,
        total_bytes=F("total_bytes") + len(entrada),
    )
    transaction.on_commit(lambda: avisos.publicar(enlace.pk, encabezado.seq))


def _comparar_y_cambiar(admitido, encabezado, entrada, huella, permitido):
    with transaction.atomic():
        enlace = _cabeza_firme(admitido.enlace)
        estado = _estado_de(enlace, encabezado, huella)
        if estado == "aceptada" and not permitido:
            estado = "en_turno"
        elif estado == "aceptada":
            _guardar_entrada(enlace, encabezado, entrada, huella)
    seq = enlace.cabeza_seq if estado in ("base_vieja", "en_turno") else encabezado.seq
    return {"estado": estado, "seq": seq}


def anexar(admitido, entrada, turno=None):
    encabezado = _entrada_valida(entrada)
    negocio = admitido.enlace.negocio_id
    if encabezado.tipo == formato.GENESIS or encabezado.negocio != negocio.bytes:
        raise Denegado(400, "entrada_ajena", admitido.instalacion.negocio)
    if turno is not None:
        _hex(turno, PATRON_HEX32, "turno_invalido")
    huella = formato.huella(entrada)
    return turnos.anexando(
        admitido.enlace_id,
        turno,
        lambda permitido: _comparar_y_cambiar(
            admitido, encabezado, entrada, huella, permitido
        ),
    )


def pedir_turno(admitido, ficha, limites):
    _hex(ficha, PATRON_HEX32, "ficha_invalida")
    try:
        turno = turnos.pedir(
            admitido.enlace_id, admitido.instalacion_id, ficha, limites
        )
    except turnos.Ocupado:
        admitido_de(admitido.instalacion)
        return {"estado": "ocupado"}
    try:
        admitido_de(admitido.instalacion)
    except Denegado:
        turnos.soltar(admitido.enlace_id, turno.token)
        raise
    cabeza = _cabeza_firme(admitido.enlace).cabeza_seq
    return {
        "estado": "tuyo",
        "turno": turno.token,
        "cabeza": cabeza,
        "plazo": limites.plazo,
    }


def soltar_turno(admitido, token):
    _hex(token, PATRON_HEX32, "turno_invalido")
    turnos.soltar(admitido.enlace_id, token)
    return {"ok": True}


def entradas(enlace, desde, limite):
    pedidas = (
        Entrada.objects.filter(
            enlace=enlace, seq__gte=desde, seq__lte=enlace.cabeza_seq
        )
        .order_by("seq")
        .values_list("contenido", flat=True)[:limite]
    )
    enviadas, total = [], 0
    for contenido in pedidas.iterator(chunk_size=8):
        if enviadas and total + len(contenido) > MAXIMO_RESPUESTA:
            break
        total += len(contenido)
        enviadas.append(_texto(contenido))
    return {"entradas": enviadas, "cabeza": enlace.cabeza_seq}


def subir_foto(enlace, seq, foto):
    if not formato.empieza_como_foto(foto):
        raise Denegado(400, "foto_invalida", enlace.negocio)
    with transaction.atomic():
        if not 1 <= seq <= _cabeza_firme(enlace).cabeza_seq:
            raise Denegado(409, "seq_fuera_de_cabeza", enlace.negocio)
        Foto.objects.update_or_create(
            enlace=enlace,
            seq=seq,
            defaults={"contenido": foto, "subida": reloj.ahora()},
        )
        recientes = Foto.objects.filter(enlace=enlace).order_by("-seq")
        conservar = list(recientes.values_list("pk", flat=True)[:FOTOS_GUARDADAS])
        Foto.objects.filter(enlace=enlace).exclude(pk__in=conservar).delete()
    return {"ok": True}


def ultima_foto(enlace, hasta):
    foto = (
        Foto.objects.filter(enlace=enlace, seq__lte=hasta)
        .order_by("-seq")
        .values_list("seq", "contenido")
        .first()
    )
    if foto is None:
        return {"seq": None, "foto": None}
    return {"seq": foto[0], "foto": _texto(foto[1])}


def subir_archivo(enlace, identificador, sobre):
    _hex(identificador, PATRON_ARCHIVO, "id_archivo_invalido")
    Archivo.objects.get_or_create(
        enlace=enlace, identificador=identificador, defaults={"contenido": sobre}
    )
    return {"ok": True}


def bajar_archivo(enlace, identificador):
    _hex(identificador, PATRON_ARCHIVO, "id_archivo_invalido")
    contenido = (
        Archivo.objects.filter(enlace=enlace, identificador=identificador)
        .values_list("contenido", flat=True)
        .first()
    )
    return {"archivo": None if contenido is None else _texto(contenido)}


def _barriendo_vencidos(funcion):
    @functools.wraps(funcion)
    def barrida(*argumentos):
        Buzon.objects.filter(vence__lte=reloj.ahora()).delete()
        return funcion(*argumentos)

    return barrida


def _buzon(identificador, **filtros):
    _hex(identificador, PATRON_HEX32, "buzon_invalido")
    buzon = Buzon.objects.filter(
        buzon=identificador, vence__gt=reloj.ahora(), **filtros
    ).first()
    if buzon is None:
        raise Denegado(404, "buzon_inexistente")
    return buzon


@_barriendo_vencidos
def abrir_buzon(admitido, identificador):
    _hex(identificador, PATRON_HEX32, "buzon_invalido")
    with transaction.atomic():
        if Buzon.objects.filter(buzon=identificador).exists():
            raise Denegado(409, "buzon_repetido", admitido.instalacion.negocio)
        Buzon.objects.filter(enlace=admitido.enlace).delete()
        vence = reloj.ahora() + timedelta(minutes=ajustes.valor("minutos_enlace"))
        Buzon.objects.create(
            buzon=identificador,
            enlace=admitido.enlace,
            abierto_por=admitido.instalacion,
            vence=vence,
        )
    return {"vence": licencia.texto_de(vence)}


@_barriendo_vencidos
def solicitar(instalacion, identificador, solicitud):
    with transaction.atomic():
        buzon = _buzon(identificador, enlace__negocio_id=instalacion.negocio_id)
        if buzon.solicitud is not None:
            raise Denegado(409, "ya_tiene_solicitud", instalacion.negocio)
        if Admitido.objects.filter(instalacion=instalacion).exists():
            raise Denegado(403, "ya_admitida", instalacion.negocio)
        _exigir_lugar(buzon.enlace)
        buzon.solicitud = solicitud
        buzon.nueva = instalacion
        buzon.save(update_fields=["solicitud", "nueva"])
    return {"ok": True}


@_barriendo_vencidos
def leer_solicitud(enlace, identificador):
    buzon = _buzon(identificador, enlace=enlace)
    if buzon.solicitud is None:
        return {"solicitud": None, "instalacion": None}
    return {
        "solicitud": _texto(buzon.solicitud),
        "instalacion": buzon.nueva.huella,
    }


@_barriendo_vencidos
def responder(enlace, identificador, respuesta):
    with transaction.atomic():
        buzon = _buzon(identificador, enlace=enlace)
        if buzon.solicitud is None:
            raise Denegado(409, "sin_solicitud", enlace.negocio)
        if buzon.respuesta is not None:
            raise Denegado(409, "ya_respondido", enlace.negocio)
        _exigir_lugar(enlace)
        Admitido.objects.create(enlace=enlace, instalacion=buzon.nueva)
        buzon.respuesta = respuesta
        buzon.save(update_fields=["respuesta"])
    return {"ok": True}


@_barriendo_vencidos
def leer_respuesta(instalacion, identificador):
    respuesta = _buzon(identificador, nueva=instalacion).respuesta
    return {"respuesta": None if respuesta is None else _texto(respuesta)}


@_barriendo_vencidos
def cerrar_buzon(enlace, identificador):
    _hex(identificador, PATRON_HEX32, "buzon_invalido")
    with transaction.atomic():
        Buzon.objects.filter(buzon=identificador, enlace=enlace).delete()
    return {"ok": True}


def _expulsar(enlace, instalacion):
    avisos.expulsar(enlace, instalacion)
    turnos.quitar(enlace, instalacion)


def quitar(admitido, huella):
    _hex(huella, licencia.PATRON_INSTALACION, "huella_invalida")
    enlace = admitido.enlace
    with transaction.atomic():
        quitada = Admitido.objects.filter(
            enlace=enlace, instalacion__huella=huella
        ).first()
        if quitada is None:
            raise Denegado(404, "no_admitida", enlace.negocio)
        if quitada.instalacion_id == admitido.instalacion_id:
            raise Denegado(409, "es_la_misma", enlace.negocio)
        if _admitidos(enlace) <= 1:
            raise Denegado(409, "ultima", enlace.negocio)
        quitada.delete()
        transaction.on_commit(lambda: _expulsar(enlace.pk, quitada.instalacion_id))
    return {"ok": True}


def _megas(total):
    return f"{total / MEGA:.1f} MB"


def _fecha(momento):
    return momento.strftime("%d/%m/%Y")


def _fotos_de(enlace):
    seqs = list(
        Foto.objects.filter(enlace=enlace)
        .order_by("-seq")
        .values_list("seq", flat=True)
    )
    return f"fotos: {len(seqs)} (última en {seqs[0]})" if seqs else "fotos: 0"


def _admitidos_de(enlace):
    registro = (
        Admitido.objects.filter(enlace=enlace)
        .order_by("desde")
        .values_list("instalacion__huella", "desde")
    )
    detalle = ", ".join(
        f"{huella[:16]} desde {_fecha(desde)}" for huella, desde in registro
    )
    return f"computadoras admitidas {len(registro)} de {enlace.negocio.equipos_permitidos}: {detalle}"


def enlace_de(negocio):
    return Enlace.objects.filter(negocio=negocio).first()


def descripcion(enlace):
    if enlace is None:
        return SIN_ENLACE
    cabeza = bytes(enlace.cabeza_huella).hex()[:12]
    return (
        f"Enlace: cabeza {enlace.cabeza_seq} ({cabeza}) | {enlace.cabeza_seq} entradas"
        f" | {_megas(enlace.total_bytes)} | {_fotos_de(enlace)} | {_admitidos_de(enlace)}"
    )


def borrar(enlace):
    with transaction.atomic():
        enlace.delete()
        anotar("enlace_borrado", enlace.negocio)
