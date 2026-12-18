import sys

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.utils.http import url_has_allowed_host_and_scheme

from . import motor
from .models import Estado

METODOS_DE_CONSULTA = ("GET", "HEAD", "OPTIONS")


def anotar_error(sender, request=None, **_):
    error = sys.exc_info()[1]
    if request is not None and isinstance(error, motor.ErrorEnlace):
        request.enlace_error = error


def _mostrar_aviso_pendiente(request):
    if not request.user.is_authenticated:
        return
    aviso = Estado.objects.filter(pk=1).values_list("aviso", flat=True).first()
    if aviso:
        messages.warning(request, aviso)
        Estado.objects.filter(pk=1).update(aviso="")


def _responder_error(request, error):
    if request.method in METODOS_DE_CONSULTA:
        return render(request, "enlace/aviso.html", {"mensaje": error.mensaje}, status=503)
    messages.error(request, error.mensaje)
    anterior = request.META.get("HTTP_REFERER", "")
    seguro = anterior and url_has_allowed_host_and_scheme(anterior, allowed_hosts={request.get_host()}, require_https=request.is_secure())
    return HttpResponseRedirect(anterior if seguro else "/")


class Errores:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not motor.activo():
            return self.get_response(request)
        inicio = motor.publicaciones()
        try:
            _mostrar_aviso_pendiente(request)
            return motor.reintentar(lambda: self._una_vez(request), puede=lambda: motor.publicaciones() == inicio)
        except motor.ErrorEnlace as error:
            return _responder_error(request, error)
        finally:
            motor.cerrar_unidad()

    def _una_vez(self, request):
        request.enlace_error = None
        respuesta = self.get_response(request)
        if request.enlace_error is not None:
            raise request.enlace_error
        return respuesta


def _guardar_estado_de(request):
    estado = dict(request.__dict__)

    def restaurar():
        from django.contrib.messages.storage import default_storage

        request.__dict__.clear()
        request.__dict__.update(estado)
        request.__dict__.pop("_cached_user", None)
        request._messages = default_storage(request)
        for archivo in request.FILES.values():
            archivo.seek(0)

    return restaurar


def _leer_cuerpo(request):
    # El cuerpo se lee antes del primer intento: un reintento ya no podría volver a leerlo.
    _ = request.POST
    if not request._read_started:
        _ = request.body


class Escritura:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        if request.method in METODOS_DE_CONSULTA or not motor.activo():
            return None
        _leer_cuerpo(request)
        restaurar = _guardar_estado_de(request)
        return motor.escribir(lambda: vista(request, *args, **kwargs), al_reintentar=restaurar)
