from django.urls import path

from . import views

app_name = "mensajes"

urlpatterns = [
    path("", views.panel, name="panel"),
    path("preparar/", views.preparar, name="preparar"),
    path("envio/<int:pk>/imagen", views.imagen, name="imagen"),
    path("envio/<int:pk>/confirmar/", views.confirmar, name="confirmar"),
    path("envio/<int:pk>/deshacer/", views.deshacer, name="deshacer"),
    path("recordatorios/", views.recordatorios, name="recordatorios"),
    path("avisos/", views.avisos, name="avisos"),
    path("avisos/nuevo/", views.aviso_nuevo, name="aviso_nuevo"),
    path("avisos/faltan/", views.faltan, name="faltan"),
    path("avisos/<int:pk>/", views.aviso, name="aviso"),
]
