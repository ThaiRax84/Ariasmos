import re

from django import forms
from django.apps import AppConfig


class ConfiguracionConfig(AppConfig):
    name = "configuracion"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Django quita ".000" antes de leer un entero y «1.000» llegaba como 1; esta expresión nunca coincide.
        forms.IntegerField.re_decimal = re.compile(r"(?!)")
