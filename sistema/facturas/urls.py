from django.urls import path

from . import views

app_name = "facturas"

urlpatterns = [
    path("", views.pendientes, name="pendientes"),
    path("sin-factura.csv", views.sin_factura, name="sin_factura"),
    path("recibo/<int:pk>/", views.del_recibo, name="del_recibo"),
    path("familia/<int:pk>/", views.perfil_familia, name="perfil_familia"),
    path("titular/<int:pk>/", views.perfil_titular, name="perfil_titular"),
    path("abrir/", views.abrir, name="abrir"),
    path("configuracion/", views.configurar, name="configurar"),
]
