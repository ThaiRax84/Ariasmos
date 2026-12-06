import csv
import re
from functools import wraps
from io import StringIO

from django import forms
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import add_never_cache_headers

from cobros.models import Pago, Recibo
from configuracion.models import con_vocabulario, parametro, zona_negocio
from cuentas.decoradores import exigir_ingresos_o_propio, requiere_ingresos, requiere_permiso
from cuentas.permisos import ve_ingresos
from nucleo.exportar import neutralizar
from titulares.models import Familia, Titular

from . import formularios, perfiles, presentacion, servicios
from .models import PerfilFiscal, SolicitudFactura

HACE = "hacer_facturas"
ADMINISTRA = "administrar_facturas"
MEDIOS = dict(Pago.MEDIOS)


def con_facturas_activas(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not servicios.activas():
            raise Http404
        return vista(request, *args, **kwargs)

    return envoltura


def _mes(request):
    try:
        return presentacion.mes_de(request.GET.get("mes"))
    except ValueError:
        return None


@requiere_permiso(HACE)
@con_facturas_activas
def pendientes(request):
    mes = _mes(request) or presentacion.mes_de(None)
    solicitudes = presentacion.visibles(SolicitudFactura.objects.select_related("perfil__familia", "perfil__titular", "recibo__pago__titular__dato_escolar__nivel", "recibo__pago__reversion"), request.user)
    pagina = Paginator(solicitudes, presentacion.POR_PAGINA).get_page(request.GET.get("pagina"))
    contexto = {
        "pagina": pagina,
        "filas": presentacion.filas_de(pagina.object_list, servicios.con_colegiaturas()),
        "mes": mes,
        "cifras": presentacion.cifras_del_mes(mes) if ve_ingresos(request.user) else None,
    }
    return render(request, "facturas/pendientes.html", contexto)


@requiere_permiso(HACE)
@requiere_ingresos
@con_facturas_activas
def sin_factura(request):
    mes = _mes(request)
    if mes is None:
        return HttpResponseBadRequest("El mes debe escribirse como AAAA-MM.")
    zona = zona_negocio()
    salida = StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(["Folio", "Fecha", "Importe", "Forma de pago"])
    for serie, folio, fecha, importe, medio in presentacion.sin_factura(mes).order_by("pago__fecha", "pk").values_list("serie", "folio", "pago__fecha", "pago__importe", "pago__medio"):
        escritor.writerow([neutralizar(valor) for valor in (f"{serie}-{folio}", fecha.astimezone(zona).date().isoformat(), presentacion.importe_plano(importe), MEDIOS[medio])])
    respuesta = HttpResponse(salida.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="sin-factura-{mes:%Y-%m}.csv"'
    respuesta["X-Content-Type-Options"] = "nosniff"
    add_never_cache_headers(respuesta)
    return respuesta


def _recibo(pk):
    consulta = Recibo.objects.select_related("pago__titular__familia", "pago__titular__dato_escolar__nivel", "pago__reversion", "solicitud_factura__perfil")
    return get_object_or_404(consulta, pk=pk)


def _solicitud_de(recibo):
    return getattr(recibo, "solicitud_factura", None)


def _post(request):
    return request.POST if request.method == "POST" else None


def _formulario_de_perfil(datos, perfil, dato, colegiaturas):
    inicial = {campo: getattr(perfil, campo) for campo in servicios.CAMPOS_PERFIL} if perfil is not None else {}
    if dato is not None:
        inicial.update(curp=dato.curp, nivel=dato.nivel_id)
    return formularios.FormularioPerfil(datos, initial=inicial, colegiaturas=colegiaturas, niveles=servicios.niveles() if colegiaturas else None)


def _pantalla_del_recibo(request, recibo, formulario=None, folio=None):
    titular = recibo.pago.titular
    solicitud = _solicitud_de(recibo)
    perfil = perfiles.de(titular)
    colegiaturas = servicios.con_colegiaturas()
    faltas = perfiles.faltantes(perfil, recibo, colegiaturas)
    if formulario is None and faltas:
        formulario = _formulario_de_perfil(None, perfil, perfiles.dato_escolar(titular), colegiaturas)
    filas = presentacion.filas_para_copiar(perfil, recibo, colegiaturas) if perfil else []
    revertido = perfiles.revertido(recibo)
    motivo = perfiles.motivo_sin_factura(recibo)
    facturada = solicitud is not None and solicitud.estado == "facturada"
    marcable = perfil is not None and not facturada and not revertido and not motivo
    contexto = {
        "recibo": recibo,
        "titular": titular,
        "solicitud": solicitud,
        "perfil": perfil,
        "dueno": servicios.dueno_de(titular),
        "revertido": revertido,
        "motivo": motivo,
        "marcable": marcable,
        "con_casilla": marcable and colegiaturas,
        "propio": perfiles.propio_sin_uso(titular) if perfil is None else None,
        "hay_programa": bool(parametro("facturas_programa")),
        "faltas": faltas,
        "formulario": formulario,
        "folio": folio or formularios.FormularioFolio(),
        "colegiaturas": colegiaturas,
        "efectivo": colegiaturas and recibo.pago.medio == Pago.EFECTIVO and perfiles.es_de_colegiatura(recibo),
        "filas": filas,
        "todo": presentacion.todo_en_lineas(filas),
        "todo_sin_escolar": presentacion.todo_en_lineas([fila for fila in filas if not fila.escolar]),
    }
    return render(request, "facturas/recibo.html", contexto)


def _solicitar(request, recibo, perfil):
    try:
        servicios.pedir(recibo, perfil, request.user, request)
    except servicios.ErrorFactura as error:
        messages.error(request, str(error))
        return False
    return True


def _pedir(request, recibo):
    perfil = perfiles.de(recibo.pago.titular)
    if perfil is None:
        return _pantalla_del_recibo(request, recibo)
    if not _solicitar(request, recibo, perfil):
        return _pantalla_del_recibo(request, recibo)
    messages.success(request, "Quedó pendiente en Facturas.")
    return redirect("facturas:pendientes")


def _guardar_datos(request, recibo):
    titular = recibo.pago.titular
    previo = perfiles.de(titular)
    formulario = _formulario_de_perfil(request.POST, previo, perfiles.dato_escolar(titular), servicios.con_colegiaturas())
    if not formulario.is_valid():
        return _pantalla_del_recibo(request, recibo, formulario=formulario)
    perfil = servicios.guardar_datos_de_titular(titular, formulario.datos_limpios, request.user, request)
    if previo is None:
        _solicitar(request, recibo, perfil)
    messages.success(request, "Datos fiscales guardados.")
    return redirect("facturas:del_recibo", pk=recibo.pk)


def _usar_propios(request, recibo):
    titular = recibo.pago.titular
    if perfiles.de(titular) is not None:
        return redirect("facturas:del_recibo", pk=recibo.pk)
    try:
        servicios.revisar_recibo(recibo)
        perfil = servicios.usar_datos_propios(titular, request.user, request)
    except servicios.ErrorFactura as error:
        messages.error(request, str(error))
        return redirect("facturas:del_recibo", pk=recibo.pk)
    _solicitar(request, recibo, perfil)
    messages.success(request, "Datos fiscales guardados.")
    return redirect("facturas:del_recibo", pk=recibo.pk)


def _marcar(request, recibo):
    folio = formularios.FormularioFolio(request.POST)
    perfil = perfiles.de(recibo.pago.titular)
    if not folio.is_valid():
        return _pantalla_del_recibo(request, recibo, folio=folio)
    try:
        if perfil is None:
            raise servicios.ErrorFactura("Faltan los datos fiscales.")
        servicios.marcar(recibo, perfil, folio.cleaned_data["folio_fiscal"], request.user, folio.cleaned_data["sin_datos_escolares"], request)
    except servicios.ErrorFactura as error:
        messages.error(request, str(error))
        return _pantalla_del_recibo(request, recibo, folio=folio)
    messages.success(request, "Facturada.")
    return redirect("facturas:del_recibo", pk=recibo.pk)


def _deshacer(request, recibo):
    solicitud = _solicitud_de(recibo)
    if solicitud is not None and servicios.deshacer(solicitud, request.user, request):
        messages.success(request, "Vuelve a quedar pendiente.")
    else:
        messages.error(request, "Este recibo no estaba marcado como facturado.")
    return redirect("facturas:del_recibo", pk=recibo.pk)


ACCIONES = {"pedir": _pedir, "guardar_datos": _guardar_datos, "usar_propios": _usar_propios, "marcar": _marcar, "deshacer": _deshacer}


@requiere_permiso(HACE)
@con_facturas_activas
def del_recibo(request, pk):
    recibo = _recibo(pk)
    exigir_ingresos_o_propio(request, recibo.pago.registrado_por_id)
    if request.method != "POST":
        return _pantalla_del_recibo(request, recibo)
    accion = ACCIONES.get(request.POST.get("accion"))
    if accion is None:
        return HttpResponseBadRequest("Acción desconocida.")
    return accion(request, recibo)


def _terminar_perfil(request):
    messages.success(request, "Datos fiscales guardados.")
    recibo = request.GET.get("recibo", "")
    if re.fullmatch(r"[0-9]{1,18}", recibo):
        return redirect("facturas:del_recibo", pk=int(recibo))
    return redirect("facturas:pendientes")


def _pantalla_de_perfil(request, formulario, titulo):
    return render(request, "facturas/perfil.html", {"formulario": formulario, "titulo": titulo, "volver": request.GET.get("recibo", "")})


@requiere_permiso(HACE)
@con_facturas_activas
def perfil_familia(request, pk):
    familia = get_object_or_404(Familia, pk=pk)
    formulario = _formulario_de_perfil(_post(request), PerfilFiscal.objects.filter(familia=familia).first(), None, False)
    if formulario.is_bound and formulario.is_valid():
        servicios.guardar_perfil(familia, formulario.datos_limpios, request.user, request)
        return _terminar_perfil(request)
    return _pantalla_de_perfil(request, formulario, con_vocabulario("Datos fiscales de la {familia_min} ") + familia.nombre)


@requiere_permiso(HACE)
@con_facturas_activas
def perfil_titular(request, pk):
    titular = get_object_or_404(Titular.todos, pk=pk)
    dueno = servicios.dueno_de(titular)
    formulario = _formulario_de_perfil(_post(request), perfiles.de(titular), perfiles.dato_escolar(titular), servicios.con_colegiaturas())
    if formulario.is_bound and formulario.is_valid():
        servicios.guardar_datos_de_titular(titular, formulario.datos_limpios, request.user, request)
        return _terminar_perfil(request)
    return _pantalla_de_perfil(request, formulario, f"Datos fiscales de {titular.nombre_completo}" if dueno is titular else con_vocabulario("Datos fiscales de la {familia_min} ") + dueno.nombre)


@requiere_permiso(HACE)
@con_facturas_activas
def abrir(request):
    destino = parametro("facturas_programa")
    try:
        if not formularios.direccion_de_programa(destino):
            raise Http404
    except forms.ValidationError:
        raise Http404
    return HttpResponseRedirect(destino)


@requiere_permiso(ADMINISTRA, reingreso=True)
@con_facturas_activas
def configurar(request):
    inicial = {"facturas_programa": parametro("facturas_programa"), "facturas_colegiaturas": bool(parametro("facturas_colegiaturas"))}
    formulario = formularios.FormularioConfiguracion(_post(request), initial=inicial, niveles=servicios.niveles())
    if formulario.is_bound and formulario.is_valid():
        valores = {"facturas_programa": formulario.cleaned_data["facturas_programa"], "facturas_colegiaturas": "1" if formulario.cleaned_data["facturas_colegiaturas"] else "0"}
        servicios.configurar(valores, formulario.rvoe_por_nivel(), request.user, request)
        messages.success(request, "Facturas guardadas.")
        return redirect("facturas:configurar")
    return render(request, "facturas/configuracion.html", {"formulario": formulario})
