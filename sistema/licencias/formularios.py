from django import forms


class EntradaSinEco(forms.TextInput):
    def format_value(self, valor):
        return None


class FormularioCodigoDeActivacion(forms.Form):
    codigo = forms.CharField(
        label="Código de activación",
        max_length=64,
        widget=EntradaSinEco(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false", "placeholder": "XXXXX-XXXXX-XXXXX-XXXXX"}),
    )
