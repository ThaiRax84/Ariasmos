from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from cuentas.decoradores import requiere_permiso

from . import activacion, servicios
from .formularios import FormularioCodigoDeActivacion
from .textos import ESTADOS, MOTIVOS, RENOVACION, RENOVACION_FALLIDA


def _dias_que_faltan(situacion):
    if situacion.vence is None or situacion.estado != "vigente":
        return None
    return max((situacion.vence - servicios.momento_efectivo()).days, 0)


def _pantalla(request, formulario, status=200):
    situacion = servicios.situacion()
    contexto = {
        "formulario": formulario,
        "situacion": situacion,
        "texto": MOTIVOS.get(situacion.motivo) or ESTADOS[situacion.estado],
        "equipos": servicios.equipos_permitidos(),
        "dias": _dias_que_faltan(situacion),
        "vence": timezone.localtime(situacion.vence) if situacion.vence else None,
        "activada": servicios.instalacion().activada,
    }
    return render(request, "licencias/estado.html", contexto, status=status)


@sensitive_post_parameters("codigo")
@requiere_permiso("administrar_licencia", reingreso="escritura")
def estado(request):
    formulario = FormularioCodigoDeActivacion(request.POST if request.method == "POST" else None)
    limitada = request.method == "POST" and activacion.frenada(request, con_permiso=True)
    if request.method == "POST" and not limitada and formulario.is_valid():
        if activacion.activar(request, formulario.cleaned_data["codigo"].strip()) == "activada":
            return redirect("licencias:estado")
    return _pantalla(request, formulario, status=429 if limitada else 200)


def _avisar_renovacion(request):
    if not servicios.instalacion().activada:
        messages.error(request, RENOVACION["apagada"])
        return
    resultado = servicios.renovar()
    mensaje = RENOVACION.get(resultado, RENOVACION_FALLIDA)
    (messages.success if resultado == "renovada" else messages.error)(request, mensaje)


@requiere_permiso("administrar_licencia")
@require_POST
def renovar(request):
    if not activacion.frenada(request, con_permiso=True):
        _avisar_renovacion(request)
    return redirect("licencias:estado")
