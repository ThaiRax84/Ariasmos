from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from auditoria.servicios import registrar
from configuracion.asistente import _disponible, _ficha_aceptada, _ficha_validada, _paso, _token_valido, con_licencia
from cuentas import servicios as cuentas_servicios
from cuentas.decoradores import requiere_permiso
from licencias.textos import FRENO

from . import servicios
from .formularios import FormularioNombre, FormularioUnirse, nombre_del_equipo

PERMISO = "aprobar_dispositivos"
AMBITO = "intentos-enlace"
CLAVE_CODIGO = "enlace_vista_codigo"
CLAVE_ESPERA = "enlace_vista_espera"
TITULO_UNIRSE = "Enlazar con el negocio"
INTRO_PEDIR = "Teclea el código que muestra la otra computadora y ponle un nombre a esta."
INTRO_ESPERAR = "La otra computadora ya recibió la solicitud."


def _estado(resumen):
    if resumen.detenido:
        return "peligro", "Dejó de compartir"
    if not resumen.conectado:
        return "aviso", "Sin conexión"
    if resumen.al_dia:
        return "bien", "Al día"
    return "pendiente", "Poniéndose al día"


def _pagina_inicio(request, formulario=None):
    resumen = servicios.resumen()
    if not resumen.activo and formulario is None:
        formulario = FormularioNombre(initial={"nombre": nombre_del_equipo()})
    return render(request, "enlace/inicio.html", {"resumen": resumen, "formulario": formulario, "estado": _estado(resumen)})


def _equipo_ajeno(equipo_hex):
    for equipo in servicios.resumen().equipos:
        if equipo.id_hex == equipo_hex and not equipo.propio:
            return equipo
    return None


@requiere_permiso(PERMISO)
def inicio(request):
    return _pagina_inicio(request)


@requiere_permiso(PERMISO, reingreso=True)
@require_POST
def encender(request):
    formulario = FormularioNombre(request.POST)
    if not formulario.is_valid():
        return _pagina_inicio(request, formulario)
    try:
        hoja = servicios.encender(formulario.cleaned_data["nombre"], request.user, request)
    except servicios.ErrorEnlace as error:
        messages.error(request, str(error))
        return redirect("enlace:inicio")
    respuesta = render(request, "enlace/hoja.html", {"hoja": hoja})
    respuesta["Cache-Control"] = "no-store"
    return respuesta


def _pagina_codigo(request):
    guardado = request.session.get(CLAVE_CODIGO)
    if not guardado:
        return redirect("enlace:inicio")
    return render(request, "enlace/codigo.html", {"codigo": guardado["texto"], "vence": parse_datetime(guardado["vence"])})


@requiere_permiso(PERMISO, reingreso=True)
@require_POST
def codigo(request):
    try:
        nuevo = servicios.nuevo_codigo(request)
    except servicios.ErrorEnlace as error:
        messages.error(request, str(error))
        return redirect("enlace:inicio")
    request.session[CLAVE_CODIGO] = {"texto": nuevo.texto, "vence": nuevo.vence.isoformat()}
    return _pagina_codigo(request)


@requiere_permiso(PERMISO)
@require_POST
def aprobar(request):
    try:
        nombre = servicios.aprobar(request, request.user)
    except servicios.TodaviaNo as error:
        messages.warning(request, str(error))
        return _pagina_codigo(request)
    except servicios.ErrorEnlace as error:
        request.session.pop(CLAVE_CODIGO, None)
        messages.error(request, str(error))
        return redirect("enlace:inicio")
    request.session.pop(CLAVE_CODIGO, None)
    messages.success(request, f"Se enlazó «{nombre}».")
    return redirect("enlace:inicio")


@requiere_permiso(PERMISO, reingreso=True)
@require_http_methods(["GET", "POST"])
def baja(request, equipo):
    ajeno = _equipo_ajeno(equipo)
    if request.method == "GET":
        if ajeno is None:
            raise Http404
        return render(request, "enlace/baja.html", {"equipo": ajeno})
    try:
        servicios.dar_de_baja(equipo, request.user, request)
    except servicios.ErrorEnlace as error:
        messages.error(request, str(error))
    else:
        quitada = f"«{ajeno.nombre}»" if ajeno else "la computadora"
        messages.success(request, f"Se dio de baja {quitada}.")
    return redirect("enlace:inicio")


def _frenada(request, con_permiso):
    if cuentas_servicios.limite_intentos_superado(request, AMBITO) or (con_permiso and cuentas_servicios.limite_instalacion_superado(AMBITO)):
        registrar("enlace_union_limitada", request=request)
        messages.error(request, FRENO)
        return True
    cuentas_servicios.contar_intento(request, AMBITO)
    if con_permiso:
        cuentas_servicios.contar_intento_instalacion(AMBITO)
    return False


def _pagina_unirse(request, formulario=None, esperando=False, estado=200):
    intro = INTRO_ESPERAR if esperando else INTRO_PEDIR
    respuesta = _paso(request, "enlace/unirse.html", formulario, "inicio", TITULO_UNIRSE, intro=intro, esperando=esperando)
    respuesta.status_code = estado
    return respuesta


def _pedir_union(request):
    ficha = _ficha_validada(request)
    enviado = request.method == "POST"
    formulario = FormularioUnirse(request.POST if enviado else None, ficha=ficha, initial={"nombre": nombre_del_equipo()})
    if not enviado:
        return _pagina_unirse(request, formulario)
    if _frenada(request, ficha or _token_valido(request.POST.get("token", ""))):
        return _pagina_unirse(request, formulario, estado=429)
    if formulario.is_valid() and _ficha_aceptada(request, formulario):
        try:
            servicios.pedir_union(request, formulario.cleaned_data["codigo"], formulario.cleaned_data["nombre"])
        except servicios.ErrorEnlace as error:
            formulario.add_error(None, str(error))
        else:
            request.session[CLAVE_ESPERA] = True
            return redirect("enlace_unirse")
    return _pagina_unirse(request, formulario)


def _completar_union(request):
    try:
        servicios.completar_union(request)
    except servicios.TodaviaNo as error:
        messages.warning(request, str(error))
        return _pagina_unirse(request, esperando=True)
    except servicios.ErrorEnlace as error:
        request.session.pop(CLAVE_ESPERA, None)
        messages.error(request, str(error))
        return redirect("enlace_unirse")
    request.session.pop(CLAVE_ESPERA, None)
    messages.success(request, "Listo. Entra con tu usuario de siempre.")
    return redirect("entrar")


@sensitive_post_parameters("token", "codigo")
@con_licencia
def unirse(request):
    _disponible(request)
    if not (request.session.get(CLAVE_ESPERA) and _ficha_validada(request)):
        return _pedir_union(request)
    if request.method != "POST":
        return _pagina_unirse(request, esperando=True)
    if request.POST.get("paso") == "continuar":
        return _completar_union(request)
    request.session.pop(CLAVE_ESPERA)
    return redirect("enlace_unirse")
