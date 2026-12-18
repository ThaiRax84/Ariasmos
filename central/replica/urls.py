from django.urls import path

from . import views

urlpatterns = [
    path("v1/enlace/crear", views.crear),
    path("v1/enlace/anexar", views.anexar),
    path("v1/enlace/turno", views.turno),
    path("v1/enlace/turno_soltar", views.turno_soltar),
    path("v1/enlace/entradas", views.entradas),
    path("v1/enlace/foto_subir", views.foto_subir),
    path("v1/enlace/foto", views.foto),
    path("v1/enlace/archivo_subir", views.archivo_subir),
    path("v1/enlace/archivo", views.archivo),
    path("v1/enlace/buzon_abrir", views.buzon_abrir),
    path("v1/enlace/solicitar", views.solicitar),
    path("v1/enlace/buzon_leer", views.buzon_leer),
    path("v1/enlace/responder", views.responder),
    path("v1/enlace/respuesta", views.respuesta),
    path("v1/enlace/buzon_cerrar", views.buzon_cerrar),
    path("v1/enlace/quitar", views.quitar),
    path("v1/enlace/avisos", views.avisos_de_enlace),
]
