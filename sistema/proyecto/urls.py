from django.urls import include, path

from cuentas import views as cuentas_views
from enlace.vistas import unirse

from . import vistas

urlpatterns = [
    path("", vistas.inicio, name="inicio"),
    path("", include("vivo.urls")),
    path("primeros-pasos/", vistas.primeros_pasos, name="primeros_pasos"),
    path("marca.css", vistas.marca_css, name="marca_css"),
    path("marca/vista.css", vistas.marca_vista_css, name="marca_vista_css"),
    path("marca/logo", vistas.marca_logo, name="marca_logo"),
    path("asistente/enlazar/", unirse, name="enlace_unirse"),
    path("asistente/", include("configuracion.urls_asistente")),
    path("enlace/", include("enlace.urls")),
    path("dispositivo/pendiente/", cuentas_views.dispositivo_pendiente, name="dispositivo_pendiente"),
    path("cuentas/", include("cuentas.urls")),
    path("titulares/", include("titulares.urls")),
    path("solicitudes/", include("solicitudes.urls")),
    path("cobros/", include("cobros.urls")),
    path("caja/", include("caja.urls")),
    path("inventario/", include("inventario.urls")),
    path("configuracion/cuentas/", include("banco.urls")),
    path("banco/", include("banco.urls_conciliacion")),
    path("configuracion/", include("configuracion.urls")),
    path("auditoria/", include("auditoria.urls")),
    path("cortes/", include("cortes.urls")),
    path("respaldos/", include("respaldos.urls")),
    path("actualizaciones/", include("actualizaciones.urls")),
    path("cobros/tarifas/", include("tarifas.urls")),
    path("rezagos/", include("rezagos.urls")),
    path("mensajes/", include("mensajes.urls")),
    path("transferencias/", include("transferencias.urls")),
    path("facturas/", include("facturas.urls")),
    path("licencia/", include("licencias.urls")),
]
