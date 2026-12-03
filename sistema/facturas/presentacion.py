import re
from datetime import date, datetime, timedelta
from typing import NamedTuple

from django.db.models import Count, Q, Sum
from django.utils import timezone

from cobros.models import Recibo
from configuracion.models import con_vocabulario, hoy_negocio, vocabulario, zona_negocio
from configuracion.moneda import formatear
from cuentas.permisos import ve_ingresos

from . import catalogos, perfiles
from .models import SolicitudFactura

MES = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
POR_PAGINA = 25


def mes_de(texto):
    if not texto:
        return hoy_negocio().replace(day=1)
    encontrado = MES.fullmatch(texto)
    if encontrado is None or not 1900 <= int(encontrado.group(1)) <= 2999:
        raise ValueError(texto)
    return date(int(encontrado.group(1)), int(encontrado.group(2)), 1)


def _limites(mes):
    siguiente = (mes.replace(day=28) + timedelta(days=4)).replace(day=1)
    zona = zona_negocio()
    return datetime.combine(mes, datetime.min.time(), zona), datetime.combine(siguiente, datetime.min.time(), zona)


def recibos_del_mes(mes):
    inicio, fin = _limites(mes)
    return Recibo.objects.filter(pago__fecha__gte=inicio, pago__fecha__lt=fin, pago__medio__in=perfiles.PAGOS_FACTURABLES, pago__reversion__isnull=True)


def visibles(solicitudes, usuario):
    return solicitudes if ve_ingresos(usuario) else solicitudes.filter(recibo__pago__registrado_por=usuario)


def sin_factura(mes):
    return recibos_del_mes(mes).exclude(solicitud_factura__estado=SolicitudFactura.FACTURADA)


def _tramos(facturados, pendientes, sin_pedir):
    cantidades = (facturados, pendientes, sin_pedir)
    total = sum(cantidades)
    anchos = [facturados * 1000 // total, pendientes * 1000 // total] if total else [0, 0]
    anchos.append(1000 - sum(anchos) if total else 0)
    tramos, desde = [], 0
    for clase, cantidad, ancho in zip(("facturado", "pendiente", "sin-factura"), cantidades, anchos):
        if cantidad:
            tramos.append({"clase": clase, "desde": desde, "ancho": ancho})
            desde += ancho
    return tramos


def cifras_del_mes(mes):
    facturada = Q(solicitud_factura__estado=SolicitudFactura.FACTURADA)
    resumen = recibos_del_mes(mes).aggregate(
        facturados=Count("pk", filter=facturada),
        pendientes=Count("pk", filter=Q(solicitud_factura__estado=SolicitudFactura.PENDIENTE)),
        pagos=Count("pk", filter=~facturada),
        importe=Sum("pago__importe", filter=~facturada),
    )
    resumen["importe"] = resumen["importe"] or 0
    resumen["sin_pedir"] = resumen["pagos"] - resumen["pendientes"]
    resumen["tramos"] = _tramos(resumen["facturados"], resumen["pendientes"], resumen["sin_pedir"])
    return resumen


def importe_plano(centavos):
    enteros, resto = divmod(centavos, 100)
    return f"{enteros}.{resto:02d}"


def concepto_del_recibo(recibo):
    nombres = dict.fromkeys(str(aplicacion.cargo) for aplicacion in recibo.pago.aplicaciones.select_related("cargo__concepto"))
    return "; ".join(nombres) or "Pago a cuenta"


class Fila(NamedTuple):
    etiqueta: str
    mostrado: str
    copia: str
    escolar: bool = False


def filas_para_copiar(perfil, recibo, colegiaturas):
    pago = recibo.pago
    filas = [
        Fila("RFC", perfil.rfc, perfil.rfc),
        Fila("Nombre", perfil.nombre, perfil.nombre),
        Fila("Código postal", perfil.codigo_postal, perfil.codigo_postal),
        Fila("Régimen", f"{perfil.regimen} · {catalogos.nombre_de_regimen(perfil.regimen)}", perfil.regimen),
        Fila("Uso", f"{perfil.uso} · {catalogos.nombre_de_uso(perfil.uso)}", perfil.uso),
    ]
    if perfil.correo:
        filas.append(Fila("Correo", perfil.correo, perfil.correo))
    concepto = concepto_del_recibo(recibo)
    filas += [Fila("Concepto", concepto, concepto), Fila("Importe", formatear(pago.importe), importe_plano(pago.importe)), Fila("Forma de pago", pago.get_medio_display(), pago.get_medio_display())]
    dato = perfiles.dato_escolar(pago.titular) if colegiaturas else None
    if dato is not None and dato.curp:
        filas.append(Fila(con_vocabulario("CURP del {titular_min}"), dato.curp, dato.curp, escolar=True))
    if dato is not None and dato.nivel is not None:
        nivel = f"{dato.nivel.nombre} · {dato.nivel.rvoe}" if dato.nivel.rvoe else dato.nivel.nombre
        filas.append(Fila("Nivel y RVOE", nivel, nivel, escolar=True))
    return filas


def todo_en_lineas(filas):
    return "\n".join(f"{fila.etiqueta}: {fila.copia}" for fila in filas)


def folio_corto(folio):
    return f"{folio[:4]}…{folio[-4:]}" if folio else ""


def cuando(fecha, hoy, zona):
    dias = (hoy - timezone.localtime(fecha, zona).date()).days
    if dias <= 0:
        return "hoy"
    return "ayer" if dias == 1 else f"hace {dias} días"


def estado_de(solicitud, faltas):
    if solicitud.estado == SolicitudFactura.FACTURADA:
        return "facturada"
    if perfiles.revertido(solicitud.recibo):
        return "cancelada"
    return "faltan" if faltas else "pendiente"


def fila_de(solicitud, perfil, colegiaturas, hoy, zona, voc):
    recibo = solicitud.recibo
    facturada = solicitud.estado == SolicitudFactura.FACTURADA
    duenos = solicitud.perfil if facturada else perfil
    faltas = [] if facturada else perfiles.faltantes(perfil, recibo, colegiaturas, voc)
    estado = estado_de(solicitud, faltas)
    detalle = {"facturada": f"Folio {folio_corto(solicitud.folio_fiscal)}", "faltan": str(faltas[0]) if faltas else "", "cancelada": "Recibo cancelado"}.get(estado, "")
    if estado == "facturada" and perfiles.revertido(recibo):
        detalle = f"Recibo cancelado · {detalle}"
    titular = recibo.pago.titular
    if duenos is None:
        dueno, fiscal = titular.nombre_completo, ""
    else:
        dueno = duenos.familia.nombre if duenos.familia_id else duenos.titular.nombre_completo
        fiscal = solicitud.datos["nombre"] if facturada else perfil.nombre
    return {"solicitud": solicitud, "dueno": dueno, "fiscal": fiscal, "recibo": recibo, "cuando": cuando(recibo.pago.fecha, hoy, zona), "importe": recibo.pago.importe, "estado": estado, "detalle": detalle}


def filas_de(solicitudes, colegiaturas):
    solicitudes = list(solicitudes)
    hoy, zona, voc = hoy_negocio(), zona_negocio(), vocabulario()
    vigentes = perfiles.vigentes([s.recibo.pago.titular for s in solicitudes if s.estado == SolicitudFactura.PENDIENTE])
    return [fila_de(s, vigentes.get(s.recibo.pago.titular_id), colegiaturas, hoy, zona, voc) for s in solicitudes]
