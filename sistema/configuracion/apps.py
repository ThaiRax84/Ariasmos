import re

from django import forms
from django.apps import AppConfig
from django.core.validators import MaxValueValidator, MinValueValidator

MAXIMO_ENTERO = 10 ** 12
MENSAJE_TOPE = "Escribe un número más corto."


class ConfiguracionConfig(AppConfig):
    name = "configuracion"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Django quita ".000" antes de leer un entero y «1.000» llegaba como 1; esta expresión nunca coincide.
        forms.IntegerField.re_decimal = re.compile(r"(?!)")
        # Sin tope, 40 dígitos (con o sin signo) llegaban a la base de datos y la desbordaban (error 500).
        forms.IntegerField.default_validators = [MinValueValidator(-MAXIMO_ENTERO, message=MENSAJE_TOPE), MaxValueValidator(MAXIMO_ENTERO, message=MENSAJE_TOPE)]
