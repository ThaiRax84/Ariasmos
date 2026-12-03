from functools import partial

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from auditoria.servicios import registrar
from configuracion.models import parametro
from cobros.models import Recibo
from cuentas.decoradores import requiere_permiso

from . import avisos as calculo
from . import gestion_avisos, servicios
from .formularios import (
    FormularioAviso,
    FormularioLimites,
    FormularioPanel,
    FormularioPrueba,
    FormularioPreparar,
)
from .models import Aviso, PlantillaMensaje

ADMINISTRAR = "administrar_mensajes"
ENVIAR = "enviar_whatsapp"
VER_TITULARES = "ver_titulares"
CABECERA_DE_FRAGMENTO = "X-Ariasmos-Fragmento"
TIPOS_MIME = {PlantillaMensaje.PNG: "image/png", PlantillaMensaje.JPEG: "image/jpeg"}


def _con_acceso(vista):
    return requiere_permiso(ENVIAR)(requiere_permiso(VER_TITULARES)(vista))


def _acceso_denegado(request):
    registrar(
        "acceso_denegado",
        request=request,
        datos={"ruta": request.path, "permisos": [ENVIAR, "ver_ingresos"]},
    )


def _envio_con_acceso(request, pk):
    envio = get_object_or_404(servicios.con_su_contexto(), pk=pk)
    try:
        servicios.exigir_acceso(envio, request.user)
    except PermissionDenied:
        _acceso_denegado(request)
        raise
    return envio


def _pagina(request, nombre, contexto):
    prefijo = "_" if CABECERA_DE_FRAGMENTO in request.headers else ""
    return render(request, f"mensajes/{prefijo}{nombre}.html", contexto)


def _ventana(request, envio):
    return _pagina(request, "ventana", servicios.ventana(envio))


def _preparar(datos, usuario):
    if datos["tipo"] == FormularioPreparar.RECIBO:
        recibo = get_object_or_404(
            Recibo.objects.select_related("pago__titular"), pk=datos["recibo"]
        )
        return servicios.preparar_recibo(recibo, usuario)
    aviso = get_object_or_404(
        Aviso.objects.select_related("plantilla").defer("plantilla__imagen"),
        pk=datos["aviso"],
    )
    return calculo.preparar_aviso(aviso, datos["cargo"], usuario, timezone.now())


@_con_acceso
@require_POST
def preparar(request):
    formulario = FormularioPreparar(request.POST)
    if not formulario.is_valid():
        raise Http404
    try:
        envio = _preparar(formulario.cleaned_data, request.user)
    except PermissionDenied:
        _acceso_denegado(request)
        raise
    except servicios.NoSePuedeEnviar as falta:
        volver = servicios.volver_a(formulario.cleaned_data["recibo"])
        return _pagina(request, "sin_envio", {"falta": falta, "volver": volver})
    return _ventana(request, envio)


@_con_acceso
@require_GET
def imagen(request, pk):
    envio = _envio_con_acceso(request, pk)
    resultado = servicios.imagen_del_envio(envio)
    if resultado is None:
        raise Http404
    return _imagen(*resultado)


def _imagen(contenido, tipo):
    respuesta = HttpResponse(contenido, content_type=TIPOS_MIME[tipo])
    respuesta["Cache-Control"] = "no-store"
    respuesta["X-Content-Type-Options"] = "nosniff"
    return respuesta


@_con_acceso
@require_GET
def imagen_del_recibo(request, pk):
    recibo = get_object_or_404(
        Recibo.objects.select_related("pago__titular", "pago__reversion"), pk=pk
    )
    try:
        servicios.exigir_permisos(request.user, recibo)
    except PermissionDenied:
        _acceso_denegado(request)
        raise
    contenido = servicios.imagen_del_recibo(recibo)
    if contenido is None:
        raise Http404
    return _imagen(contenido, PlantillaMensaje.PNG)


def _cambiar(request, pk, accion):
    envio = _envio_con_acceso(request, pk)
    accion(envio, request.user)
    return _ventana(request, envio)


@_con_acceso
@require_POST
def confirmar(request, pk):
    return _cambiar(request, pk, servicios.confirmar)


@_con_acceso
@require_POST
def deshacer(request, pk):
    return _cambiar(request, pk, servicios.deshacer)


def _resumen_de_recordatorios(filas):
    por_tipo = {tipo: 0 for tipo in (Aviso.ANTES, Aviso.ATRASO, calculo.TOPE)}
    for fila in filas:
        por_tipo[fila["tipo"]] += 1
    return {
        "enviados": sum(f["situacion"] == calculo.ENVIADO for f in filas),
        "total": len(filas),
        "por_tipo": por_tipo,
        "siguiente": next(
            (f for f in filas if f["situacion"] == calculo.POR_MANDAR), None
        ),
    }


@_con_acceso
@require_GET
def recordatorios(request):
    filas = calculo.pendientes(timezone.now())
    for fila in filas:
        fila["ficha"] = servicios.enlace_a_la_ficha(
            fila["contacto"], fila["titular"], request.user
        )
    return render(
        request,
        "mensajes/recordatorios.html",
        {"filas": filas, **_resumen_de_recordatorios(filas)},
    )


@requiere_permiso(ADMINISTRAR, reingreso=True)
def panel(request):
    plantillas = list(PlantillaMensaje.objects.defer("imagen"))
    formulario = FormularioPanel(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        plantillas=plantillas,
        initial={"modo": parametro("whatsapp_modo")},
    )
    if request.method == "POST" and formulario.is_valid():
        try:
            servicios.guardar_configuracion(
                formulario.cleaned_data["modo"], formulario.cambios(), request.user
            )
        except ValueError as error:
            formulario.add_error(None, str(error))
        else:
            messages.success(request, "Guardado.")
            return redirect("mensajes:panel")
    return render(
        request,
        "mensajes/panel.html",
        {
            "formulario": formulario,
            "filas": servicios.filas_del_panel(formulario, plantillas),
            "prueba": FormularioPrueba(plantillas=plantillas),
        },
    )


@requiere_permiso(ADMINISTRAR, reingreso=True)
@require_POST
def prueba(request):
    plantillas = list(PlantillaMensaje.objects.defer("imagen"))
    formulario = FormularioPrueba(request.POST, plantillas=plantillas)
    volver = reverse("mensajes:panel")
    if not formulario.is_valid():
        falta = servicios.NoSePuedeEnviar("Elige el mensaje y escribe tu número de WhatsApp.")
        return _pagina(request, "sin_envio", {"falta": falta, "volver": volver})
    plantilla = get_object_or_404(PlantillaMensaje, clave=formulario.cleaned_data["plantilla"])
    try:
        contexto = servicios.ventana_de_prueba(
            plantilla, formulario.cleaned_data["telefono_prueba"]
        )
    except servicios.NoSePuedeEnviar as falta:
        return _pagina(request, "sin_envio", {"falta": falta, "volver": volver})
    return _pagina(request, "ventana_de_prueba", contexto)


@requiere_permiso(ADMINISTRAR, reingreso=True)
@require_GET
def imagen_de_prueba(request, clave):
    plantilla = get_object_or_404(PlantillaMensaje, clave=clave)
    contenido = servicios.imagen_de_prueba(plantilla)
    if contenido is None:
        raise Http404
    return _imagen(*contenido)


def _pantalla_de_avisos(request, formulario, limites):
    receptores = gestion_avisos.receptores()
    contexto = {
        "filas": gestion_avisos.filas(),
        "limites": limites,
        "sin_envio": ", ".join(
            gestion_avisos.DIAS_DE_LA_SEMANA[d] for d in limites["dias_sin_envio"]
        )
        or "Ninguno",
        "formulario": formulario,
        "aceptaron": sum(r.falta is None for r in receptores),
        "total": len(receptores),
        "caben_mas": Aviso.objects.count() < Aviso.MAXIMO_DE_AVISOS,
    }
    return render(request, "mensajes/avisos.html", contexto)


@requiere_permiso(ADMINISTRAR, reingreso=True)
def avisos(request):
    limites = gestion_avisos.limites()
    if request.method != "POST":
        inicial = {**limites, "dias_sin_envio": [str(d) for d in limites["dias_sin_envio"]]}
        return _pantalla_de_avisos(request, FormularioLimites(initial=inicial), limites)
    if request.POST.get("accion") != "limites":
        return redirect("mensajes:avisos")
    formulario = FormularioLimites(request.POST)
    if not formulario.is_valid():
        return _pantalla_de_avisos(request, formulario, limites)
    datos = formulario.cleaned_data
    gestion_avisos.guardar_limites(
        datos["maximo"],
        datos["dias_sin_envio"],
        request.user,
    )
    messages.success(request, "Guardado.")
    return redirect("mensajes:avisos")


def _guardar_aviso(request, aviso):
    formulario = FormularioAviso(
        request.POST if request.method == "POST" else None, aviso=aviso
    )
    if request.method == "POST" and formulario.is_valid():
        nuevo = aviso or Aviso(momento=formulario.cleaned_data["momento"])
        try:
            gestion_avisos.guardar(
                nuevo,
                formulario.cleaned_data["plantilla"],
                formulario.cleaned_data.get("dias"),
                list(formulario.cleaned_data.get("agrupaciones") or []),
                request.user,
            )
        except ValueError as error:
            formulario.add_error(None, str(error))
        else:
            messages.success(request, "Aviso guardado.")
            return redirect("mensajes:avisos")
    return render(
        request, "mensajes/aviso.html", {"formulario": formulario, "aviso": aviso}
    )


ACCIONES_DEL_AVISO = {
    "activar": partial(gestion_avisos.cambiar_activo, activo=True),
    "desactivar": partial(gestion_avisos.cambiar_activo, activo=False),
    "borrar": gestion_avisos.borrar,
}


@requiere_permiso(ADMINISTRAR, reingreso=True)
def aviso_nuevo(request):
    return _guardar_aviso(request, None)


@requiere_permiso(ADMINISTRAR, reingreso=True)
def aviso(request, pk):
    objeto = get_object_or_404(Aviso.objects.select_related("plantilla"), pk=pk)
    accion = ACCIONES_DEL_AVISO.get(request.POST.get("accion"))
    if request.method != "POST" or accion is None:
        return _guardar_aviso(request, objeto)
    try:
        accion(objeto, usuario=request.user)
    except ValueError as error:
        messages.error(request, str(error))
    return redirect("mensajes:avisos")


@requiere_permiso(ADMINISTRAR, reingreso=True)
@require_GET
def faltan(request):
    filas = [
        (
            r,
            gestion_avisos.FALTAS[r.falta],
            servicios.enlace_al_consentimiento(r.contacto, request.user),
        )
        for r in gestion_avisos.receptores()
        if r.falta
    ]
    return render(request, "mensajes/faltan.html", {"filas": filas})
