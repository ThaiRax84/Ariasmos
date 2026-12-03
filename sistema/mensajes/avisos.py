from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone

from cobros import libro
from cobros.models import Cargo
from configuracion.models import parametro, zona_negocio
from rezagos import calculo as rezagos
from rezagos.calculo import ESTADOS, con_efectivo
from titulares import contactos

from . import servicios, texto, variables
from .models import Aviso, Envio

SEMANA = timedelta(days=7)
DIAS_DE_MARGEN_DE_ATRASO = 7
CALCULABLES = frozenset(variables.EJEMPLOS) - {"folio"}
MOMENTOS_DEL_MAXIMO = (Aviso.ANTES, Aviso.ATRASO)
MAXIMOS_POR_SEMANA = (1, 14)
SIN_DATO = "En pausa: el mensaje usa un dato que este aviso no tiene"
TOPE = "tope"
ENVIADO = "enviado"
POR_MANDAR = "por_mandar"
SIN_PERMISO = "sin_permiso"
SIN_NUMERO = "sin_numero"
YA_NO_PUEDE_PASAR = "Ya no puede pasar"


def pausa(aviso):
    sin_dato = aviso.momento != Aviso.PAGO and not CALCULABLES.issuperset(
        variables.usadas(aviso.plantilla.texto)
    )
    return SIN_DATO if sin_dato else ""


def maximo_por_semana():
    minimo, maximo = MAXIMOS_POR_SEMANA
    return min(max(parametro("avisos_maximo_semana"), minimo), maximo)


def dias_sin_envio():
    texto = str(parametro("avisos_dias_sin_envio"))
    return {int(d) for d in texto.split(",") if d.strip().isdigit() and int(d) <= 6}


def _inicio_del_dia(hoy):
    return timezone.make_aware(datetime.combine(hoy, time.min), zona_negocio())


def _usados(ahora, inicio_del_dia):
    filas = (
        Envio.objects.filter(momento__in=MOMENTOS_DEL_MAXIMO)
        .filter(
            Q(estado=Envio.ENVIADO, confirmado_en__gte=ahora - SEMANA)
            | Q(estado=Envio.PREPARADO, creado__gte=inicio_del_dia)
        )
        .order_by()
        .values("contacto_id")
        .annotate(total=Count("id"))
    )
    return defaultdict(int, {f["contacto_id"]: f["total"] for f in filas})


def _fechas_del_aviso(aviso, hoy):
    if aviso.momento == Aviso.ANTES:
        return hoy + timedelta(days=1), hoy + timedelta(days=aviso.dias)
    lejos = hoy - timedelta(days=aviso.dias + DIAS_DE_MARGEN_DE_ATRASO)
    return lejos, hoy - timedelta(days=aviso.dias)


def _cargos_del_aviso(aviso, hoy):
    cargos = Cargo.objects.filter(
        titular__estado__in=ESTADOS, titular__interno=False
    ).exclude(origen=Cargo.RECARGO)
    agrupaciones = [a.pk for a in aviso.agrupaciones.all()]
    if agrupaciones:
        cargos = cargos.filter(titular__agrupacion__in=agrupaciones)
    desde, hasta = _fechas_del_aviso(aviso, hoy)
    return (
        con_efectivo(libro.con_saldo(cargos))
        .filter(saldo__gt=0, efectivo__gte=desde, efectivo__lte=hasta)
        .select_related("concepto", "titular__agrupacion")
        .order_by("titular_id", "efectivo", "id")
    )


def _el_mas_antiguo_de_cada_titular(cargos):
    primeros = {}
    for cargo in cargos:
        primeros.setdefault(cargo.titular_id, cargo)
    return list(primeros.values())


def _activos():
    avisos = Aviso.objects.filter(activo=True).exclude(momento=Aviso.PAGO)
    avisos = avisos.select_related("plantilla").defer("plantilla__imagen")
    return [a for a in avisos.prefetch_related("agrupaciones") if not pausa(a)]


def _tipo(aviso, cargo, sin_credito):
    if aviso.momento == Aviso.ATRASO and cargo.titular_id in sin_credito:
        return TOPE
    return aviso.momento


def _etiqueta(tipo, cargo, hoy):
    if tipo == TOPE:
        return YA_NO_PUEDE_PASAR
    if tipo == Aviso.ANTES:
        return f"Vence el {cargo.efectivo:%d/%m/%Y}"
    dias = (hoy - cargo.efectivo).days
    return f"{dias} {'día' if dias == 1 else 'días'} de atraso"


def _preparado_hoy(envio, inicio_del_dia):
    return (
        envio is not None
        and envio.estado == Envio.PREPARADO
        and envio.creado >= inicio_del_dia
    )


def _situacion(envio, contacto, numero):
    if envio is not None and envio.estado == Envio.ENVIADO:
        return ENVIADO
    falta = servicios.falta_de(contacto, numero) if contacto else "telefono"
    if falta == "telefono":
        return SIN_NUMERO
    return SIN_PERMISO if falta else POR_MANDAR


def _con_cupo(filas, usados, maximo):
    por_contacto = defaultdict(list)
    for fila in filas:
        if fila["situacion"] == POR_MANDAR and not fila["preparado"]:
            por_contacto[fila["contacto"].pk].append(fila)
    admitidas = set()
    for contacto_id, propias in por_contacto.items():
        propias.sort(key=lambda f: (f["cargo"].efectivo, f["cargo"].pk, f["aviso"].pk))
        cupo = max(maximo - usados[contacto_id], 0)
        admitidas.update((f["aviso"].pk, f["cargo"].pk) for f in propias[:cupo])
    return [
        f
        for f in filas
        if f["situacion"] != POR_MANDAR or f["preparado"] or (f["aviso"].pk, f["cargo"].pk) in admitidas
    ]


def pendientes(ahora):
    hoy = libro.fecha_local(ahora)
    if hoy.weekday() in dias_sin_envio():
        return []
    inicio_del_dia = _inicio_del_dia(hoy)
    activos = _activos()
    elegidos = [
        (aviso, cargo)
        for aviso in activos
        for cargo in _el_mas_antiguo_de_cada_titular(_cargos_del_aviso(aviso, hoy))
    ]
    if not elegidos:
        return []
    titulares = [cargo.titular for _, cargo in elegidos]
    principales = contactos.principales(titulares)
    telefono_de = servicios.lector_de_telefonos()
    envios = {
        (e.aviso_id, e.cargo_id): e
        for e in Envio.objects.filter(
            aviso__in=activos, cargo__in=[cargo.pk for _, cargo in elegidos]
        )
    }
    sin_credito = {
        titular_id
        for titular_id, situacion in rezagos.evaluar(
            hoy, ids=[t.pk for t in titulares]
        ).items()
        if situacion.sin_credito
    }
    filas = []
    for aviso, cargo in elegidos:
        contacto = principales[cargo.titular_id]
        envio = envios.get((aviso.pk, cargo.pk))
        situacion = _situacion(envio, contacto, telefono_de(contacto) if contacto else "")
        tipo = _tipo(aviso, cargo, sin_credito)
        filas.append(
            {
                "titular": cargo.titular,
                "contacto": contacto,
                "grupo": cargo.titular.agrupacion,
                "aviso": aviso,
                "cargo": cargo,
                "texto": _etiqueta(tipo, cargo, hoy),
                "tipo": tipo,
                "situacion": situacion,
                "preparado": situacion == POR_MANDAR
                and _preparado_hoy(envio, inicio_del_dia),
                "envio": envio,
            }
        )
    return _con_cupo(filas, _usados(ahora, inicio_del_dia), maximo_por_semana())


def preparar_aviso(aviso, cargo_pk, usuario, ahora):
    servicios.exigir_permisos(usuario)
    fila = next(
        (
            f
            for f in pendientes(ahora)
            if f["aviso"].pk == aviso.pk and f["cargo"].pk == cargo_pk
        ),
        None,
    )
    if fila is None:
        raise servicios.NoSePuedeEnviar(servicios.SIN_ENVIO_DEL_AVISO)
    contacto, numero = servicios.destinatario(fila["titular"], usuario)
    servicios.comprobar_enlace(
        contacto, numero, texto.del_cargo(fila["cargo"], contacto, aviso.plantilla)
    )
    envio = servicios.obtener_o_crear(
        f"aviso-{aviso.pk}-{cargo_pk}",
        usuario,
        plantilla=aviso.plantilla,
        contacto=contacto,
        titular=fila["titular"],
        aviso=aviso,
        cargo=fila["cargo"],
        destino_final=numero[-4:],
    )
    if envio.estado != Envio.ENVIADO:
        Envio.objects.filter(pk=envio.pk).update(
            estado=Envio.PREPARADO, creado=ahora, motivo=""
        )
        envio.refresh_from_db()
    return envio
