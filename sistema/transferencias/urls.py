from django.urls import path

from . import views

app_name = "transferencias"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("configuracion/", views.configuracion, name="configuracion"),
]
