from django import forms

from configuracion.models import vocabulario
from proyecto.dependencias import ConDependencias, depende
from titulares.models import Agrupacion

from . import gestion_avisos, variables
from .models import Aviso, PlantillaMensaje


class FormularioPreparar(forms.Form):
    RECIBO = "recibo"
    AVISO = "aviso"

    tipo = forms.ChoiceField(choices=[(RECIBO, RECIBO), (AVISO, AVISO)])
    recibo = forms.IntegerField(required=False, min_value=1)
    aviso = forms.IntegerField(required=False, min_value=1)
    cargo = forms.IntegerField(required=False, min_value=1)

    def clean(self):
        datos = super().clean()
        pedidos = (
            ("recibo",) if datos.get("tipo") == self.RECIBO else ("aviso", "cargo")
        )
        if datos.get("tipo") and not all(datos.get(campo) for campo in pedidos):
            raise forms.ValidationError("Falta indicar qué mensaje preparar.")
        return datos


class FormularioPanel(forms.Form):
    modo = forms.ChoiceField(choices=[("app", "Aplicación de WhatsApp"), ("web", "Navegador (WhatsApp Web)")], widget=forms.RadioSelect)
    quitar = forms.CharField(required=False, max_length=40)

    def __init__(self, *args, plantillas, **kwargs):
        super().__init__(*args, **kwargs)
        self.plantillas = plantillas
        for plantilla in plantillas:
            self.fields[f"texto_{plantilla.clave}"] = forms.CharField(
                label=plantilla.nombre,
                required=False,
                max_length=variables.LARGO_MAXIMO_TEXTO,
                widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Sin texto"}),
                initial=variables.para_mostrar(plantilla.texto),
            )
            self.fields[f"imagen_{plantilla.clave}"] = forms.FileField(
                label="Subir imagen", required=False
            )

    def _texto_de(self, plantilla):
        return variables.desde_mostrado(self.cleaned_data[f"texto_{plantilla.clave}"])

    def cambios(self):
        quitar = self.cleaned_data["quitar"]
        return [
            (
                p,
                self._texto_de(p),
                self.cleaned_data[f"imagen_{p.clave}"],
                p.clave == quitar,
            )
            for p in self.plantillas
        ]


class FormularioPrueba(forms.Form):
    plantilla = forms.ChoiceField(label="Mensaje")
    telefono_prueba = forms.CharField(label="Tu número de WhatsApp", max_length=30)

    def __init__(self, *args, plantillas, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plantilla"].choices = [(p.clave, p.nombre) for p in plantillas]


ETIQUETAS_DIAS = {Aviso.ANTES: "Días (que faltan)", Aviso.ATRASO: "Días (de atraso)"}


class FormularioAviso(ConDependencias, forms.Form):
    momento = forms.ChoiceField(
        label="¿Cuándo se manda?",
        choices=[m for m in Aviso.MOMENTOS if m[0] != Aviso.PAGO],
    )
    dias = forms.IntegerField(
        label="Días (de atraso o que faltan)", min_value=1, required=False
    )
    plantilla = forms.ModelChoiceField(
        label="¿Qué mensaje?",
        queryset=PlantillaMensaje.objects.defer("imagen"),
        empty_label=None,
    )
    agrupaciones = forms.ModelMultipleChoiceField(
        queryset=Agrupacion.objects.filter(activa=True),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, aviso=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.aviso = aviso
        self.fields["agrupaciones"].label = f"¿A qué {vocabulario()['agrupaciones_min']}? Si no marcas ninguna, a todos"
        if aviso is None:
            depende(self, "dias", "momento", list(ETIQUETAS_DIAS), etiquetas=ETIQUETAS_DIAS, maximos=Aviso.MAXIMO_DIAS)
            return
        del self.fields["momento"]
        self.initial = {
            "dias": aviso.dias,
            "plantilla": aviso.plantilla_id,
            "agrupaciones": [a.pk for a in aviso.agrupaciones.all()],
        }
        if aviso.momento == Aviso.PAGO:
            del self.fields["dias"], self.fields["agrupaciones"]
        else:
            self.fields["dias"].label = ETIQUETAS_DIAS[aviso.momento]

    @property
    def momento_elegido(self):
        return self.aviso.momento if self.aviso else self.cleaned_data.get("momento")

    def clean(self):
        datos = super().clean()
        maximo = Aviso.MAXIMO_DIAS.get(self.momento_elegido)
        if maximo and not 1 <= (datos.get("dias") or 0) <= maximo:
            self.add_error("dias", f"Escribe un número de días entre 1 y {maximo}.")
        return datos


class FormularioLimites(forms.Form):
    maximo = forms.IntegerField(
        label="Máximo de avisos por persona en una semana", min_value=1, max_value=14
    )
    dias_sin_envio = forms.MultipleChoiceField(
        label="Días sin envíos",
        choices=list(enumerate(gestion_avisos.DIAS_DE_LA_SEMANA)),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def clean_dias_sin_envio(self):
        return [int(d) for d in self.cleaned_data["dias_sin_envio"]]
