import re
import unicodedata

from django import forms

from configuracion.models import con_vocabulario
from proyecto.dependencias import depende

from . import catalogos, identificadores, servicios
from .models import NivelEscolar, PerfilFiscal

AVISO_RFC = "Revisa el RFC: el último carácter no coincide."
AVISO_CURP = "Revisa la CURP: el último carácter no coincide."
CODIGO_POSTAL = re.compile(r"[0-9]{5}")
CLAVE_RVOE = re.compile(r"[A-Za-z0-9]{0,20}")
FOLIO_FISCAL = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
AYUDAS = {
    "rfc": "13 letras y números si es persona, 12 si es empresa.",
    "codigo_postal": "El de su domicilio ante el SAT, que puede no ser el de su casa.",
    "regimen": "Viene en sus documentos del SAT. Lo más común es Sueldos y salarios.",
}
AYUDA_REQUIERE = "Si hoy dice que no, se le piden los datos después, al cobrar."
AYUDA_RVOE = "La autorización oficial de la escuela. Una por cada nivel que impartes."
MAXIMO_PROGRAMA = 300
LINEA_O_CONTROL = ("Cc", "Zl", "Zp")
SIN_ESPACIOS_NI_SIMBOLOS = re.compile(r"[^\s\x00-\x20\x7f-￿<>\"\\^`{|}]+")


class SelectUso(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex=subindex, attrs=attrs)
        if value:
            opcion["attrs"]["data-regimenes"] = " ".join(catalogos.regimenes_de(value))
        return opcion


def _opciones_de_uso(regimen):
    claves = set(catalogos.usos_de(regimen)) or catalogos.CLAVES_USO
    return [("", "Elige…")] + [(clave, f"{clave} · {nombre}") for clave, nombre in catalogos.USOS if clave in claves]


def campos_fiscales(colegiaturas, regimen=""):
    campos = {
        "rfc": forms.CharField(label="RFC", max_length=30, required=False, widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "placeholder": "MOLL850312AB1"})),
        "nombre": forms.CharField(label="Nombre o razón social", max_length=254, required=False, widget=forms.TextInput(attrs={"autocomplete": "off"})),
        "codigo_postal": forms.CharField(label="Código postal fiscal", max_length=10, required=False, widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off", "placeholder": "50000"})),
        "regimen": forms.CharField(label="Régimen fiscal", required=False, widget=forms.Select(attrs={"data-regimen": ""}, choices=[("", "Elige…")] + [(clave, f"{clave} · {nombre}") for clave, nombre in catalogos.REGIMENES])),
        "uso": forms.CharField(label="Uso", required=False, widget=SelectUso(attrs={"data-uso": ""}, choices=_opciones_de_uso(regimen))),
        "correo": forms.EmailField(label="Correo", max_length=254, required=False),
    }
    if colegiaturas:
        campos["curp"] = forms.CharField(label=con_vocabulario("CURP del {titular_min}"), max_length=30, required=False, widget=forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false"}))
        campos["nivel"] = forms.ModelChoiceField(label="Nivel", queryset=NivelEscolar.objects.none(), required=False, empty_label="Elige…")
        campos["curp"].escolar = campos["nivel"].escolar = True
    campos["revisado"] = forms.BooleanField(label="Ya lo revisé", required=False)
    for nombre, texto in AYUDAS.items():
        campos[nombre].ayuda = texto
    return campos


def _revisar_perfil(datos, revisado):
    limpios, errores = {}, {}
    rfc = identificadores.revisar_rfc(datos["rfc"])
    if not rfc["valor"]:
        errores["rfc"] = "Escribe el RFC."
    elif not rfc["forma"]:
        errores["rfc"] = "El RFC no tiene la forma correcta: 12 caracteres si es empresa, 13 si es persona."
    elif not rfc["digito"] and not revisado:
        errores["rfc"] = AVISO_RFC
    else:
        limpios["rfc"] = rfc["valor"]
    limpios["nombre"] = (datos["nombre"] or "").strip()
    if not limpios["nombre"]:
        errores["nombre"] = "Escribe el nombre o razón social."
    elif any(unicodedata.category(caracter) in LINEA_O_CONTROL for caracter in limpios["nombre"]):
        errores["nombre"] = "El nombre va en una sola línea, sin saltos ni caracteres especiales."
    limpios["codigo_postal"] = (datos["codigo_postal"] or "").strip()
    if not CODIGO_POSTAL.fullmatch(limpios["codigo_postal"]):
        errores["codigo_postal"] = "El código postal tiene 5 números."
    limpios["regimen"], limpios["uso"] = datos["regimen"], datos["uso"]
    if limpios["regimen"] not in catalogos.CLAVES_REGIMEN:
        errores["regimen"] = "Elige el régimen fiscal."
    elif limpios["uso"] not in catalogos.usos_de(limpios["regimen"]):
        errores["uso"] = "Elige un uso que corresponda a ese régimen."
    limpios["correo"] = datos["correo"] or ""
    return limpios, errores


def _revisar_escolar(datos, revisado):
    limpios, errores = {"nivel": datos.get("nivel"), "curp": ""}, {}
    if (datos.get("curp") or "").strip():
        curp = identificadores.revisar_curp(datos["curp"])
        if not curp["forma"]:
            errores["curp"] = "La CURP no tiene la forma correcta: 18 caracteres."
        elif not curp["digito"] and not revisado:
            errores["curp"] = AVISO_CURP
        else:
            limpios["curp"] = curp["valor"]
    return limpios, errores


def revisar(datos, colegiaturas, con_perfil=True):
    limpios, errores = _revisar_perfil(datos, datos["revisado"]) if con_perfil else ({}, {})
    if colegiaturas:
        escolares, fallas = _revisar_escolar(datos, datos["revisado"])
        limpios.update(escolares)
        errores.update(fallas)
    return limpios, errores


class FormularioPerfil(forms.Form):
    def __init__(self, *args, colegiaturas, niveles, **kwargs):
        super().__init__(*args, **kwargs)
        regimen = self.data.get("regimen") or self.initial.get("regimen") or ""
        self.fields.update(campos_fiscales(colegiaturas, regimen))
        self.colegiaturas = colegiaturas
        if colegiaturas:
            self.fields["nivel"].queryset = niveles
        self.datos_limpios = {}

    def clean(self):
        datos = super().clean()
        pedidos = {campo: datos.get(campo) for campo in self.fields}
        self.datos_limpios, errores = revisar(pedidos, self.colegiaturas)
        for campo, mensaje in errores.items():
            self.add_error(campo, mensaje)
        return datos


class FormularioFolio(forms.Form):
    folio_fiscal = forms.CharField(label="Folio fiscal", max_length=60, required=False)
    sin_datos_escolares = forms.BooleanField(label="Esta factura no es de colegiatura", required=False, widget=forms.CheckboxInput(attrs={"form": "marcar-factura"}))

    def clean_folio_fiscal(self):
        folio = (self.cleaned_data["folio_fiscal"] or "").strip()
        if not FOLIO_FISCAL.fullmatch(folio):
            raise forms.ValidationError("El folio fiscal tiene 5 grupos de letras y números separados por guiones, por ejemplo 5F2A9C1E-0000-0000-0000-000000000000.")
        return folio.upper()


def direccion_de_programa(texto):
    direccion = (texto or "").strip()
    if not direccion:
        return ""
    partes = re.match(r"https://([^/?#]*)", direccion)
    if len(direccion) > MAXIMO_PROGRAMA or not SIN_ESPACIOS_NI_SIMBOLOS.fullmatch(direccion) or partes is None:
        raise forms.ValidationError("Escribe una dirección que empiece con https:// y no lleve espacios.")
    anfitrion = partes.group(1)
    sitio = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9.-]*)(?::([0-9]{1,5}))?", anfitrion)
    if sitio is None:
        raise forms.ValidationError("La dirección debe llevar el sitio, sin usuario ni contraseña.")
    if sitio.group(2) is not None and not 1 <= int(sitio.group(2)) <= 65535:
        raise forms.ValidationError("El puerto de la dirección debe estar entre 1 y 65535.")
    return direccion


class FormularioConfiguracion(forms.Form):
    facturas_programa = forms.CharField(label="Enlace del programa de facturas", max_length=MAXIMO_PROGRAMA + 100, required=False, widget=forms.TextInput(attrs={"placeholder": "https://", "autocomplete": "off"}))
    facturas_colegiaturas = forms.BooleanField(label="", required=False)

    def __init__(self, *args, niveles, **kwargs):
        super().__init__(*args, **kwargs)
        self.niveles = list(niveles)
        self.fields["facturas_colegiaturas"].label = con_vocabulario("Pedir CURP, nivel y clave RVOE del {titular_min}")
        for nivel in self.niveles:
            self.fields[f"rvoe_{nivel.pk}"] = forms.CharField(label=f"Clave RVOE de {nivel.nombre}", max_length=40, required=False, initial=nivel.rvoe)
            self.fields[f"rvoe_{nivel.pk}"].ayuda = AYUDA_RVOE

    def clean_facturas_programa(self):
        return direccion_de_programa(self.cleaned_data["facturas_programa"])

    def clean(self):
        datos = super().clean()
        for nombre, campo in self.fields.items():
            if nombre.startswith("rvoe_") and nombre in datos:
                clave = datos[nombre].strip().upper()
                if not CLAVE_RVOE.fullmatch(clave):
                    self.add_error(nombre, "Usa solo letras y números, hasta 20.")
                datos[nombre] = clave
        return datos

    def rvoe_por_nivel(self):
        return {nivel: self.cleaned_data[f"rvoe_{nivel.pk}"] for nivel in self.niveles}


def agregar_al_alta(formulario, colegiaturas, niveles):
    nombres = {"nombre": "nombre_fiscal", "correo": "correo_fiscal" if "correo" in formulario.fields else "correo"}
    formulario.fields["requiere_factura"] = forms.ChoiceField(label="¿Requiere factura?", choices=[("no", "No"), ("si", "Sí")], initial="no", required=False, widget=forms.RadioSelect)
    formulario.fields["requiere_factura"].factura = True
    formulario.fields["requiere_factura"].ayuda = AYUDA_REQUIERE
    formulario.campos_fiscales = {}
    for canonico, campo in campos_fiscales(colegiaturas, formulario.data.get("regimen") or "").items():
        nombre = nombres.get(canonico, canonico)
        campo.factura = True
        formulario.fields[nombre] = campo
        formulario.campos_fiscales[nombre] = canonico
        depende(formulario, nombre, "requiere_factura", ["si"])
    if colegiaturas:
        formulario.fields["nivel"].queryset = niveles
    formulario.colegiaturas = colegiaturas
    formulario.ayuda_rvoe = AYUDA_RVOE
    formulario.perfil_existente = None
    formulario.datos_fiscales = {}


def revisar_alta(formulario):
    datos = formulario.cleaned_data
    if datos.get("requiere_factura") != "si":
        return
    familia = datos.get("familia")
    formulario.perfil_existente = PerfilFiscal.objects.filter(familia=familia).first() if familia else None
    pedidos = {canonico: datos.get(nombre) for nombre, canonico in formulario.campos_fiscales.items()}
    formulario.fiscales_ignorados = formulario.perfil_existente is not None and any(pedidos.get(campo) for campo in servicios.CAMPOS_PERFIL)
    formulario.datos_fiscales, errores = revisar(pedidos, formulario.colegiaturas, con_perfil=formulario.perfil_existente is None)
    nombres = {canonico: nombre for nombre, canonico in formulario.campos_fiscales.items()}
    for canonico, mensaje in errores.items():
        formulario.add_error(nombres[canonico], mensaje)
