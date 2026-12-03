from functools import cache

from django.db.models import Sum

from cobros import libro, recibo_pdf
from cobros.models import Cargo
from configuracion.models import Negocio, hoy_negocio
from configuracion.moneda import formatear

from . import variables


def _rellenar(plantilla, valores):
    usadas = variables.usadas(plantilla.texto)
    limpios = {
        nombre: variables.limpiar_valor(valores[nombre]()) for nombre in usadas
    }
    return variables.rellenar(plantilla.texto, limpios)


def del_recibo(recibo, contacto, plantilla):
    resumen = recibo_pdf.resumen(recibo)
    titular, pago = resumen["titular"], resumen["pago"]
    pendientes = cache(lambda: libro.pendientes_de([titular.pk]))

    def dias_de_atraso():
        hoy = hoy_negocio()
        return str(
            max(
                (
                    (hoy - p.vencimiento).days
                    for p in pendientes()
                    if p.vencimiento < hoy
                ),
                default=0,
            )
        )

    valores = {
        "nombre": lambda: contacto.nombre,
        "alumno": lambda: titular.nombre_completo,
        "concepto": lambda: ", ".join(
            dict.fromkeys(a.cargo.concepto.nombre for a in resumen["aplicaciones"])
        ),
        "importe": lambda: formatear(pago.importe),
        "adeudo": lambda: formatear(sum(p.saldo for p in pendientes())),
        "fecha": lambda: libro.fecha_local(pago.fecha).strftime("%d/%m/%Y"),
        "dias": dias_de_atraso,
        "folio": lambda: str(recibo),
        "negocio": lambda: Negocio.actual().nombre,
    }
    return _rellenar(plantilla, valores)


def _adeudo_de(titular):
    return (
        libro.con_saldo(Cargo.objects.filter(titular=titular))
        .filter(saldo__gt=0)
        .order_by()
        .aggregate(total=Sum("saldo"))["total"]
        or 0
    )


def del_cargo(cargo, contacto, plantilla):
    dias = (cargo.efectivo - hoy_negocio()).days
    valores = {
        "nombre": lambda: contacto.nombre,
        "alumno": lambda: cargo.titular.nombre_completo,
        "concepto": lambda: cargo.concepto.nombre,
        "importe": lambda: formatear(cargo.saldo),
        "adeudo": lambda: formatear(_adeudo_de(cargo.titular)),
        "fecha": lambda: cargo.efectivo.strftime("%d/%m/%Y"),
        "dias": lambda: str(abs(dias)),
        "negocio": lambda: Negocio.actual().nombre,
    }
    return _rellenar(plantilla, valores)
