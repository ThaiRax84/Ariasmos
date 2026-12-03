from django import forms
from django.core.exceptions import ValidationError

from configuracion.models import parametro
from nucleo import telefono

from .models import CampoContacto, Contacto, RelacionContacto


def campos_activos():
    return list(CampoContacto.objects.filter(activo=True))


def prefijo():
    return str(parametro("prefijo_pais_telefono"))


def formatear_telefono(valor):
    actual = prefijo()
    digitos = parametro("digitos_telefono_nacional")
    if digitos == 10 or not (valor.startswith(actual) and len(valor) == len(actual) + digitos):
        return telefono.formatear(valor, actual)
    nacional = valor[len(actual):]
    primero = len(nacional) % 4 or 4
    grupos = [nacional[:primero]] + [nacional[i:i + 4] for i in range(primero, len(nacional), 4)]
    return f"+{actual} " + " ".join(grupos)


def normalizar_telefono(texto):
    try:
        return telefono.normalizar(texto, prefijo(), parametro("digitos_telefono_nacional"))
    except telefono.TelefonoInvalido:
        raise ValidationError(
            f"Teléfono no válido: escribe {parametro('digitos_telefono_nacional')} dígitos, o el número completo con +{prefijo()}."
        )


class CampoTelefono(forms.CharField):
    acepta = "digitos"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.maximo_tecleo = parametro("digitos_telefono_nacional")

    def prepare_value(self, valor):
        texto = str(valor or "")
        inicio = prefijo()
        if texto.isdigit() and texto.startswith(inicio) and len(texto) == len(inicio) + self.maximo_tecleo:
            return texto[len(inicio):]
        return valor

    def clean(self, valor):
        valor = super().clean(valor)
        if not valor:
            return ""
        return normalizar_telefono(valor)


def campo_formulario(campo, exigir_obligatorios):
    requerido = campo.obligatorio and exigir_obligatorios
    if campo.tipo == CampoContacto.TELEFONO:
        return CampoTelefono(label=campo.etiqueta, required=requerido, max_length=30, widget=forms.TextInput(attrs={"autocomplete": "tel-national"}))
    if campo.tipo == CampoContacto.CORREO:
        return forms.EmailField(label=campo.etiqueta, required=requerido, max_length=150)
    return forms.CharField(label=campo.etiqueta, required=requerido, max_length=200)


class FormularioContacto(forms.Form):
    contacto_nombre = forms.CharField(label="Nombre del contacto", max_length=150)
    contacto_relacion = forms.ModelChoiceField(label="Relación", queryset=RelacionContacto.objects.none(), required=False)

    def __init__(self, *args, exigir_obligatorios=True, inicial_contacto=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.campos = campos_activos()
        self.fields["contacto_relacion"].queryset = RelacionContacto.objects.filter(activa=True)
        for campo in self.campos:
            self.fields[campo.clave] = campo_formulario(campo, exigir_obligatorios)
        if inicial_contacto is not None:
            self.initial.setdefault("contacto_nombre", inicial_contacto.nombre)
            self.initial.setdefault("contacto_relacion", inicial_contacto.relacion_id)
            self.initial.setdefault("acepta_whatsapp", inicial_contacto.acepta_whatsapp)
            self.initial.setdefault("baja_whatsapp", inicial_contacto.baja_whatsapp)
            for campo in self.campos:
                self.initial.setdefault(campo.clave, inicial_contacto.valor(campo))

    def valores(self):
        return {str(c.pk): self.cleaned_data.get(c.clave, "") or "" for c in self.campos}


def mostrar_valor(campo, valor):
    if not valor:
        return ""
    if campo.tipo == CampoContacto.TELEFONO:
        return formatear_telefono(valor)
    return valor


def detalle(contacto):
    filas = []
    for campo in CampoContacto.objects.all():
        valor = contacto.valor(campo)
        if valor:
            filas.append((campo.etiqueta, mostrar_valor(campo, valor), campo.principal))
    return filas


def editables(contacto):
    datos = {}
    for campo in CampoContacto.objects.all():
        valor = contacto.valor(campo)
        if valor:
            datos[campo.etiqueta] = {"clave": campo.clave, "crudo": valor, "tipo": campo.tipo}
    return datos


def principal(titular):
    if titular.familia_id:
        compartido = Contacto.objects.filter(familia_id=titular.familia_id, principal=True).select_related("relacion").first()
        if compartido is not None:
            return compartido
    return Contacto.objects.filter(titular=titular, principal=True).select_related("relacion").first()


def principales(titulares):
    familias = {t.familia_id for t in titulares if t.familia_id}
    de_familia = {
        c.familia_id: c
        for c in Contacto.objects.filter(familia_id__in=familias, principal=True)
    }
    de_titular = {
        c.titular_id: c
        for c in Contacto.objects.filter(
            titular_id__in=[t.pk for t in titulares], principal=True
        )
    }
    return {
        t.pk: de_familia.get(t.familia_id) or de_titular.get(t.pk) for t in titulares
    }
