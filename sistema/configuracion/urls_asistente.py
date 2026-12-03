from django.urls import path

from . import asistente
from .asistente import con_licencia

app_name = "asistente"

urlpatterns = [
    path("licencia/", asistente.licencia, name="licencia"),
    path("", con_licencia(asistente.inicio), name="inicio"),
    path("revisar/", con_licencia(asistente.revisar), name="revisar"),
    path("personalizar/", con_licencia(asistente.personalizar), name="personalizar"),
    path("grupos/", con_licencia(asistente.grupos), name="grupos"),
    path("conceptos/", con_licencia(asistente.conceptos), name="conceptos"),
    path("marca/", con_licencia(asistente.marca), name="marca"),
    path("marca/vista.css", con_licencia(asistente.vista_marca_css), name="vista_marca"),
    path("marca/logo", con_licencia(asistente.logo_asistente), name="logo"),
    path("credito/", con_licencia(asistente.credito), name="credito"),
    path("pago/", con_licencia(asistente.pago), name="pago"),
    path("caja/", con_licencia(asistente.caja), name="caja"),
    path("reglas/", con_licencia(asistente.reglas), name="reglas"),
    path("cortes/", con_licencia(asistente.cortes), name="cortes"),
    path("usuario/", con_licencia(asistente.usuario), name="usuario"),
    path("codigo/", con_licencia(asistente.codigo), name="codigo"),
]
