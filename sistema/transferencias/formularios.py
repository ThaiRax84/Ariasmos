import re

from django import forms

from cobros.formularios import CampoImportePositivo
from configuracion.models import hoy_negocio

from . import instituciones, seguridad, servicios

CLAVE_VALIDA = re.compile(r"[A-Z0-9]{6,30}")


class FormularioTransferencia(forms.Form):
    clave_rastreo = forms.CharField(label="Clave de rastreo", max_length=60, help_text="Viene en el comprobante. Puedes pegarla tal cual.")
    monto = CampoImportePositivo(label="Monto", help_text="Lo que dice el comprobante. El programa aplica lo que comprueba.")
    emisor = forms.ChoiceField(label="Banco que envió", required=False, help_text="Si lo sabes, elígelo. Si no, el programa intenta deducirlo y, si no puede, te lo pide.")
    fecha = forms.DateField(label="Fecha de la transferencia", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["emisor"].choices = [("", "Que el programa lo deduzca")] + [(i.clave, i.nombre) for i in instituciones.catalogo().lista]
        self.fields["fecha"].initial = hoy_negocio()

    def clean_clave_rastreo(self):
        clave = seguridad.normalizar_clave(self.cleaned_data["clave_rastreo"])
        if not CLAVE_VALIDA.fullmatch(clave):
            raise forms.ValidationError("Escribe solo letras y números, tal como viene en el comprobante.")
        return clave

    def clean_fecha(self):
        fecha = self.cleaned_data["fecha"] or hoy_negocio()
        if fecha > hoy_negocio():
            raise forms.ValidationError("La fecha no puede ser de un día que todavía no llega.")
        return fecha


class FormularioConfiguracion(forms.Form):
    recepcion = forms.BooleanField(label="Clave tecleada en recepción", required=False)
    reintentos = forms.CharField(label="Si todavía no se refleja, volver a revisar a los (minutos)", max_length=20, help_text="De 1 a 3 valores de 1 a 1440, de menor a mayor y separados por comas. Por ejemplo: 5, 30, 120.")

    def clean_reintentos(self):
        minutos = servicios.reintentos_validos(self.cleaned_data["reintentos"].replace(" ", ""))
        if minutos is None:
            raise forms.ValidationError("Escribe de 1 a 3 números de menor a mayor, de 1 a 1440 minutos, separados por comas.")
        return ",".join(str(m) for m in minutos)
