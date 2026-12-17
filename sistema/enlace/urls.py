from django.urls import path, re_path

from . import vistas

app_name = "enlace"

urlpatterns = [
    path("", vistas.inicio, name="inicio"),
    path("encender/", vistas.encender, name="encender"),
    path("codigo/", vistas.codigo, name="codigo"),
    path("aprobar/", vistas.aprobar, name="aprobar"),
    re_path(r"^baja/(?P<equipo>[0-9a-f]{32})/$", vistas.baja, name="baja"),
]
