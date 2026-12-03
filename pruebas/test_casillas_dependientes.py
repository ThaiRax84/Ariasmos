from html.parser import HTMLParser

from django import forms
from django.urls import reverse

from configuracion.models import Parametro
from facturas.models import PerfilFiscal
from inventario.formularios import FormularioRegistro
from inventario.models import RegistroInventario
from mensajes.formularios import FormularioAviso
from mensajes.models import Aviso, PlantillaMensaje
from proyecto.dependencias import ConDependencias, declaradas
from titulares.models import CampoContacto, Familia, Titular

from .conftest import cliente
from .test_facturas import datos_fiscales, escena  # noqa: F401
from .test_formularios_adaptables import EXCLUIDAS, argumentos, clases, instanciar, rutas_sin_argumentos


def test_alta_usa_solo_lo_que_corresponde_a_la_familia_y_a_la_factura(personas):
    c = cliente(personas["dir"])
    obligatorios = {campo.clave: "5512345678" if campo.tipo == "telefono" else "a@example.mx" for campo in CampoContacto.objects.filter(obligatorio=True)}
    existente = Familia.objects.create(nombre="Existente")

    def alta(nombre, **extra):
        base = {"nombre": nombre, "apellidos": "Prueba", "contacto_nombre": "Resp", "constancia_consentimiento": "on", **obligatorios}
        return c.post(reverse("titulares:nuevo"), {**base, **extra})

    assert alta("Uno", familia=existente.pk, familia_nueva="Otra").status_code == 302
    assert Titular.objects.get(nombre="Uno").familia_id == existente.pk and not Familia.objects.filter(nombre="Otra").exists()
    assert alta("Dos", familia_nueva="Nueva").status_code == 302
    assert Titular.objects.get(nombre="Dos").familia.nombre == "Nueva"
    pagina = c.get(reverse("titulares:nuevo")).content.decode()
    assert 'data-depende-de="familia" data-mostrar-si=""' in pagina

    assert alta("Tres", requiere_factura="no", rfc="basura", codigo_postal="x", curp="y").status_code == 302
    assert not PerfilFiscal.objects.exists()
    assert alta("Cuatro", requiere_factura="si", rfc="basura").status_code == 200 and not Titular.objects.filter(nombre="Cuatro").exists()


def test_aviso_registro_y_recibo_declaran_lo_que_depende_de_una_eleccion(escena):  # noqa: F811
    personas, _, recibo, nivel = escena
    plantilla = PlantillaMensaje.objects.first()
    nuevo = FormularioAviso({"momento": Aviso.ATRASO, "dias": "400", "plantilla": plantilla.pk})
    assert not nuevo.is_valid() and "dias" in nuevo.errors
    regla = declaradas(FormularioAviso())["dias"]
    assert regla["valores"] == [Aviso.ANTES, Aviso.ATRASO] and regla["maximos"] == {k: v for k, v in Aviso.MAXIMO_DIAS.items()}
    pago = Aviso.objects.filter(momento=Aviso.PAGO).first() or Aviso.objects.create(momento=Aviso.PAGO, plantilla=plantilla)
    editar = FormularioAviso({"plantilla": plantilla.pk, "dias": "9"}, aviso=pago)
    assert "dias" not in editar.fields and "agrupaciones" not in editar.fields and editar.is_valid()

    registro = declaradas(FormularioRegistro())["motivo"]
    assert set(registro["etiquetas"]) == {RegistroInventario.ENTRADA, RegistroInventario.MERMA}

    Parametro.objects.filter(clave="facturas_colegiaturas").update(valor="1")
    c = cliente(personas["op"])
    ruta = reverse("facturas:del_recibo", args=[recibo.pk])
    assert c.post(ruta, {"accion": "guardar_datos", **datos_fiscales(nivel)}).status_code == 302
    pantalla = c.get(ruta).content.decode()
    assert 'name="sin_datos_escolares"' in pantalla
    assert pantalla.count('data-depende-de="sin_datos_escolares" data-ocultar-si="on"') >= 2


def _valores_del_control(control):
    if isinstance(control, forms.BooleanField):
        return ["", "on"]
    return [str(valor) for valor, _ in list(control.choices)[:8]]


def test_todo_campo_que_no_aplica_se_ignora_y_el_que_aplica_y_es_obligatorio_se_valida(personas):
    revisados = 0
    for clase in clases():
        base = instanciar(clase)
        if not isinstance(base, ConDependencias):
            continue
        for nombre, regla in declaradas(base).items():
            control = base.fields[regla["de"]]
            for valor in _valores_del_control(control):
                sin_campo = clase({regla["control"]: valor}, **argumentos(clase))
                sin_campo.full_clean()
                lleno = clase({regla["control"]: valor, base.add_prefix(nombre): "zz"}, **argumentos(clase))
                lleno.full_clean()
                if not lleno.aplica(nombre):
                    assert nombre not in lleno.errors, (clase.__name__, nombre, valor)
                    assert lleno.cleaned_data.get(nombre) == sin_campo.cleaned_data.get(nombre), (clase.__name__, nombre, valor)
                elif lleno.fields[nombre].required:
                    assert nombre in sin_campo.errors, (clase.__name__, nombre, valor)
                else:
                    continue
                revisados += 1
    assert revisados > 40


class Pantalla(HTMLParser):
    def __init__(self):
        super().__init__()
        self.formularios = [{"nombres": {}, "dependientes": []}]
        self.actual = self.formularios[0]
        self.select = None

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        if etiqueta == "form":
            self.actual = {"nombres": {}, "dependientes": []}
            self.formularios.append(self.actual)
        nombre = atributos.get("name")
        if etiqueta in ("input", "select", "textarea") and nombre:
            opciones = self.actual["nombres"].setdefault(nombre, set())
            if etiqueta == "input" and atributos.get("type") in ("radio", "checkbox"):
                opciones.add(atributos.get("value", "on"))
                if atributos.get("type") == "checkbox":
                    opciones.add("")
            elif etiqueta == "select":
                self.select = opciones
        if etiqueta == "option" and self.select is not None:
            self.select.add(atributos.get("value", ""))
        if "data-depende-de" in atributos:
            self.actual["dependientes"].append(atributos)

    def handle_endtag(self, etiqueta):
        if etiqueta == "select":
            self.select = None
        if etiqueta == "form":
            self.actual = self.formularios[0]


def test_toda_dependencia_dibujada_nombra_un_campo_del_mismo_formulario_con_valores_que_existen(escena):  # noqa: F811
    personas, _, recibo, _ = escena
    c = cliente(personas["dir"])
    rutas = [reverse(r) for r in rutas_sin_argumentos() if r not in EXCLUIDAS and not r.startswith("asistente:")]
    rutas += [reverse("facturas:del_recibo", args=[recibo.pk])]
    dependientes = 0
    for ruta in rutas:
        respuesta = c.get(ruta)
        if respuesta.status_code != 200 or "text/html" not in respuesta.get("Content-Type", ""):
            continue
        pantalla = Pantalla()
        pantalla.feed(respuesta.content.decode())
        todos = {nombre: opciones for f in pantalla.formularios for nombre, opciones in f["nombres"].items()}
        for formulario in pantalla.formularios:
            for atributos in formulario["dependientes"]:
                control = atributos["data-depende-de"]
                ambito = todos if formulario is pantalla.formularios[0] else formulario["nombres"]
                assert control in ambito, (ruta, control)
                for clave in ("data-mostrar-si", "data-ocultar-si"):
                    if clave in atributos and ambito[control]:
                        assert set(atributos[clave].split(" ")) <= ambito[control], (ruta, control, atributos[clave])
                dependientes += 1
    assert dependientes > 20
