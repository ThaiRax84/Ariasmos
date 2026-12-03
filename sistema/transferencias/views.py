from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render

from auditoria.servicios import diferencias, registrar
from banco.models import CuentaBancaria
from configuracion.models import Parametro, parametro
from cuentas.decoradores import requiere_permiso

from . import presentacion, servicios
from .formularios import FormularioConfiguracion, FormularioTransferencia
from .models import APLICADO, RECEPCION

REGISTRA = "registrar_transferencias"
CONFIGURA = "configurar_transferencias"
APAGADA = "El registro de transferencias está apagado. Quien configura las transferencias puede encenderlo."


def _valores():
    return {"transferencias_recepcion": parametro("transferencias_recepcion"), "transferencias_reintentos": parametro("transferencias_reintentos")}


def _registrar(request, formulario):
    c = servicios.registrar(RECEPCION, formulario.cleaned_data, request.user)
    aviso = messages.success if c.estado == APLICADO else messages.warning
    aviso(request, f"{c.get_estado_display()}. {c.motivo}" if c.motivo else c.get_estado_display())
    return redirect("transferencias:lista")


@requiere_permiso(REGISTRA)
def lista(request):
    encendida = bool(parametro("transferencias_recepcion"))
    formulario = FormularioTransferencia(request.POST if request.method == "POST" and encendida else None)
    if request.method == "POST":
        if not encendida:
            messages.error(request, APAGADA)
        elif formulario.is_valid():
            return _registrar(request, formulario)
    return render(request, "transferencias/lista.html", {"formulario": formulario, "filas": presentacion.filas_para(request.user), "encendida": encendida})


@requiere_permiso(CONFIGURA, reingreso=True)
def configuracion(request):
    formulario = FormularioConfiguracion(request.POST if request.method == "POST" else None, initial={"recepcion": bool(parametro("transferencias_recepcion")), "reintentos": parametro("transferencias_reintentos")})
    if request.method == "POST" and formulario.is_valid():
        antes = _valores()
        with transaction.atomic():
            Parametro.objects.update_or_create(clave="transferencias_recepcion", defaults={"valor": "1" if formulario.cleaned_data["recepcion"] else "0"})
            Parametro.objects.update_or_create(clave="transferencias_reintentos", defaults={"valor": formulario.cleaned_data["reintentos"]})
            registrar("transferencias_configuradas", usuario=request.user, datos={"cambios": diferencias(antes, _valores())}, request=request)
        messages.success(request, "Transferencias guardadas.")
        return redirect("transferencias:configuracion")
    return render(request, "transferencias/configuracion.html", {"formulario": formulario, "cuenta": CuentaBancaria.principal_activa()})
