from django import template

from facturas import formularios, servicios
from facturas.models import SolicitudFactura

register = template.Library()


@register.filter
def pide_revisar(formulario):
    avisos = (formularios.AVISO_RFC, formularios.AVISO_CURP)
    return bool(formulario.data.get("revisado")) or any(mensaje in avisos for errores in formulario.errors.values() for mensaje in errores)


@register.filter
def del_bloque_fiscal(formulario):
    return [campo for campo in formulario.visible_fields() if getattr(campo.field, "factura", False)]


@register.inclusion_tag("facturas/_boton.html", takes_context=True)
def factura_del_recibo(context, recibo):
    usuario = context["request"].user
    estado = None
    if servicios.disponibles_para(usuario):
        estado = SolicitudFactura.objects.filter(recibo=recibo).values_list("estado", flat=True).first() or "sin_pedir"
    return {"recibo": recibo, "estado": estado}
