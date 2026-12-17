import re
import socket

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from configuracion.formularios import FormularioAsistenteLicencia
from licencias.formularios import EntradaSinEco

LARGO_NOMBRE = 40
BYTES_NOMBRE = 120
CARACTERES_NOMBRE = r"\w .-"
NO_VALIDO = re.compile(rf"[^{CARACTERES_NOMBRE}]")
CODIGO_ENLACE = re.compile(r"[A-Z0-9]{12}")


def nombre_del_equipo():
    return NO_VALIDO.sub("", socket.gethostname())[:LARGO_NOMBRE].strip()


def _cabe_en_bytes(valor):
    if len(valor.encode()) > BYTES_NOMBRE:
        raise ValidationError("El nombre es demasiado largo.")


class CampoNombreEquipo(forms.CharField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label", "Nombre de esta computadora")
        kwargs.setdefault("max_length", LARGO_NOMBRE)
        kwargs.setdefault("validators", [RegexValidator(rf"^[{CARACTERES_NOMBRE}]+$", "Usa solo letras, números, espacios, punto, guion y guion bajo."), _cabe_en_bytes])
        kwargs.setdefault("widget", forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "data-enlace-acepta": "nombre"}))
        super().__init__(*args, **kwargs)


class CampoCodigoEnlace(forms.CharField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label", "Código de la otra computadora")
        kwargs.setdefault("max_length", 16)
        kwargs.setdefault("widget", EntradaSinEco(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false", "placeholder": "XXXX-XXXX-XXXX", "data-enlace-acepta": "codigo"}))
        super().__init__(*args, **kwargs)

    def to_python(self, valor):
        return re.sub(r"[\s-]", "", super().to_python(valor)).upper()

    def validate(self, valor):
        super().validate(valor)
        if valor and not CODIGO_ENLACE.fullmatch(valor):
            raise ValidationError("El código son 12 letras y números, en tres grupos de cuatro.")


class FormularioNombre(forms.Form):
    nombre = CampoNombreEquipo()


class FormularioUnirse(forms.Form):
    token = FormularioAsistenteLicencia.base_fields["token"]
    codigo = CampoCodigoEnlace()
    nombre = CampoNombreEquipo()

    def __init__(self, *args, ficha=False, **kwargs):
        super().__init__(*args, **kwargs)
        if ficha:
            del self.fields["token"]
