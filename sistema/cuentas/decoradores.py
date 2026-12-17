from functools import wraps
from urllib.parse import urlencode, urlsplit

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse

from auditoria.servicios import registrar

from .permisos import ve_ingresos, ve_ingresos_o_propio
from .servicios import reingreso_vigente


def requiere_sesion(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("entrar"), "siguiente")
        return vista(request, *args, **kwargs)

    envoltura.permisos_requeridos = ()
    return envoltura


def _pide_reingreso(reingreso, request):
    return reingreso is True or (reingreso == "escritura" and request.method not in ("GET", "HEAD", "OPTIONS"))


REGRESO_ENVIO = "regreso_tras_confirmar"


def _pagina_de_origen(request):
    origen = request.META.get("HTTP_REFERER", "")
    if origen and url_has_allowed_host_and_scheme(origen, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        partes = urlsplit(origen)
        return partes.path + ("?" + partes.query if partes.query else "")
    return reverse("inicio")


def _pedir_confirmacion(request):
    if request.method == "GET":
        request.session.pop(REGRESO_ENVIO, None)
        return redirect(reverse("confirmar") + "?" + urlencode({"siguiente": request.get_full_path()}))
    request.session[REGRESO_ENVIO] = _pagina_de_origen(request)
    return redirect("confirmar")


def requiere_permiso(*permisos, reingreso=False):
    def decorador(vista):
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), reverse("entrar"), "siguiente")
            if not any(request.user.tiene_permiso(p) for p in permisos):
                registrar("acceso_denegado", request=request, datos={"ruta": request.path, "permisos": list(permisos)})
                raise PermissionDenied
            if _pide_reingreso(reingreso, request) and not reingreso_vigente(request):
                return _pedir_confirmacion(request)
            return vista(request, *args, **kwargs)

        envoltura.permisos_requeridos = permisos
        return envoltura

    return decorador


def exigir_ingresos_o_propio(request, autor_id):
    if not ve_ingresos_o_propio(request.user, autor_id):
        registrar("acceso_denegado", request=request, datos={"ruta": request.path, "permisos": ["ver_ingresos"]})
        raise PermissionDenied


def requiere_ingresos(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not ve_ingresos(request.user):
            registrar("acceso_denegado", request=request, datos={"ruta": request.path, "permisos": ["ver_ingresos"]})
            raise PermissionDenied
        return vista(request, *args, **kwargs)

    return envoltura
