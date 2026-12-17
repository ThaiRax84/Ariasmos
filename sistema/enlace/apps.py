from django.apps import AppConfig
from django.core.signals import got_request_exception
from django.db.models.signals import post_migrate, pre_migrate


class EnlaceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "enlace"
    verbose_name = "Datos compartidos entre computadoras"

    def ready(self):
        from . import middleware, motor

        pre_migrate.connect(motor.suspender, dispatch_uid="enlace_suspender")
        post_migrate.connect(motor.reanudar, dispatch_uid="enlace_reanudar")
        got_request_exception.connect(middleware.anotar_error, dispatch_uid="enlace_error")
