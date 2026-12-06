import re

from django import forms
from django.apps import AppConfig

MAXIMO_ENTERO = 10 ** 12


class ConfiguracionConfig(AppConfig):
    name = "configuracion"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Django quita ".000" antes de leer un entero y «1.000» llegaba como 1; esta expresión nunca coincide.
        forms.IntegerField.re_decimal = re.compile(r"(?!)")
        self._poner_tope_a_los_enteros()

    @staticmethod
    def _poner_tope_a_los_enteros():
        # Sin tope, 40 dígitos llegaban a la base de datos y la desbordaban (error 500).
        original = forms.IntegerField.__init__

        def con_tope(self, *args, max_value=None, **kwargs):
            original(self, *args, max_value=MAXIMO_ENTERO if max_value is None else max_value, **kwargs)

        forms.IntegerField.__init__ = con_tope
