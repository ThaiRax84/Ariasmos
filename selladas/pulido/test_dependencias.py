"""P6, P7 y P8 del contrato 22: casillas que dependen de una elección (mecanismo de `proyecto/dependencias.py`)."""
import datetime
import importlib
import inspect
import pkgutil
import warnings
from collections import deque
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest
from django import forms
from django.apps import apps
from django.urls import reverse

from configuracion.models import Parametro
from cuentas.models import PermisoRol
from proyecto.dependencias import MARCADO, ConDependencias, declaradas
from pruebas.conftest import cliente
from pruebas.test_flujos import datos_alta
from titulares.models import Familia, Titular

from .ayudas import formularios, problemas_de_dependencias, recorrer_asistente

RFC_FICTICIO = "EKU9003173C9"  # ejemplo público de comprobación del SAT
RFC_INVALIDO = "NO-ES-UN-RFC"

# ---------------------------------------------------------------- P6


def _fijar(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": str(valor)})


def _alta_con_facturas(personas):
    _fijar("facturas_activas", 1)
    PermisoRol.objects.get_or_create(rol=personas["dir"].rol, permiso="hacer_facturas")
    return cliente(personas["dir"])


def _errores(respuesta):
    formulario = (respuesta.context or {}).get("formulario") if respuesta.context is not None else None
    return dict(formulario.errors) if formulario is not None else respuesta.status_code


def _formulario_alta():
    from titulares.formularios import FormularioAlta

    return FormularioAlta(con_facturas=True)


def _hacer_que_aplique(datos, formulario, nombre, vistos=()):
    """Si `nombre` depende de otra elección, la pone en un valor que lo hace aplicar (y así hacia arriba)."""
    regla = getattr(formulario.fields.get(nombre), "depende", None)
    if not regla or regla["valores"] is None or nombre in vistos:
        return
    _hacer_que_aplique(datos, formulario, regla["de"], (*vistos, nombre))
    valor = _valor_control(formulario.fields[regla["de"]], regla, aplica=True)
    if valor is not NADA:
        _poner(datos, regla["control"], valor)


def _fiscales_llenos(formulario, rfc):
    valores = {}
    for nombre, campo in formulario.fields.items():
        if not getattr(campo, "factura", False) or nombre == "requiere_factura":
            continue
        valores[nombre] = _valor_valido(campo) if "rfc" not in nombre else rfc
    return valores


@pytest.mark.django_db
def test_p6_alta_usa_solo_la_familia_elegida(personas):
    c = _alta_con_facturas(personas)
    unica = Familia.objects.create(nombre="Familia Uno")
    formulario = _formulario_alta()
    assert "familia" in formulario.fields and "familia_nueva" in formulario.fields

    # Existente elegida y «nueva» llena: se usa la existente y no se crea otra.
    datos = {**datos_alta("Carla"), "familia": str(unica.pk), "familia_nueva": "Familia Dos"}
    _hacer_que_aplique(datos, formulario, "familia")
    respuesta = c.post(reverse("titulares:nuevo"), datos)
    assert respuesta.status_code == 302, f"Con una existente elegida y «nueva» llena el alta se rechazó: {_errores(respuesta)}"
    assert Titular.objects.get(nombre="Carla").familia_id == unica.pk
    assert not Familia.objects.filter(nombre="Familia Dos").exists(), "Se creó la familia nueva aunque se eligió una existente"

    # Al revés: sin existente elegida, se usa la nueva.
    datos = {**datos_alta("Diego"), "familia": "", "familia_nueva": "Familia Tres"}
    _hacer_que_aplique(datos, formulario, "familia_nueva")
    respuesta = c.post(reverse("titulares:nuevo"), datos)
    assert respuesta.status_code == 302, _errores(respuesta)
    diego = Titular.objects.get(nombre="Diego")
    assert diego.familia is not None and diego.familia.nombre == "Familia Tres"


@pytest.mark.django_db
def test_p6_alta_sin_factura_no_guarda_ni_valida_lo_fiscal(personas):
    from facturas.models import DatoEscolar, PerfilFiscal

    _fijar("facturas_colegiaturas", 1)
    c = _alta_con_facturas(personas)
    formulario = _formulario_alta()
    assert "requiere_factura" in formulario.fields
    fiscales = _fiscales_llenos(formulario, RFC_INVALIDO)
    assert fiscales, "El alta con facturas no muestra campos fiscales"

    for numero, rfc in enumerate((RFC_INVALIDO, RFC_FICTICIO)):
        nombre = f"Elena{numero}"
        respuesta = c.post(reverse("titulares:nuevo"), {**datos_alta(nombre), **_fiscales_llenos(formulario, rfc), "requiere_factura": "no"})
        assert respuesta.status_code == 302, f"Con «¿Requiere factura?» en No se validaron los campos fiscales: {_errores(respuesta)}"
        assert Titular.objects.filter(nombre=nombre).exists()
    assert not PerfilFiscal.objects.exists() and not DatoEscolar.objects.exists(), "Con «No» se guardaron datos fiscales o escolares"

    # Control: con «Sí» el RFC inválido sí se valida.
    respuesta = c.post(reverse("titulares:nuevo"), {**datos_alta("Fausto"), **fiscales, "requiere_factura": "si"})
    assert respuesta.status_code == 200 and not Titular.objects.filter(nombre="Fausto").exists(), "Con «Sí» no se validó el RFC"


# ---------------------------------------------------------------- P7

NADA = object()
BASURA = "zzz-no-aplica"


def _importar_todo():
    import proyecto

    raiz = str(Path(proyecto.__file__).resolve().parent.parent)
    for app in apps.get_app_configs():
        if not str(Path(app.path).resolve()).startswith(raiz):
            continue
        for info in pkgutil.walk_packages([app.path], prefix=app.name + "."):
            if ".migrations" in info.name or ".management" in info.name:
                continue
            importlib.import_module(info.name)


def _subclases(clase):
    for sub in clase.__subclasses__():
        yield sub
        yield from _subclases(sub)


def _clases_con_dependencias():
    _importar_todo()
    return sorted({c for c in _subclases(ConDependencias) if issubclass(c, forms.BaseForm)}, key=lambda c: (c.__module__, c.__name__))


def _recursos():
    """Contexto de construcción por NOMBRE de parámetro (no por formulario): lo que un formulario pide para dibujar todos sus campos."""
    from cobros.models import ConceptoCobro
    from configuracion.models import vocabulario
    from cuentas.models import Usuario
    from titulares.models import Agrupacion

    grupo = Agrupacion.objects.get_or_create(nombre="Grupo norte")[0]
    conceptos = list(ConceptoCobro.objects.all())
    return {
        "concepto": lambda: ConceptoCobro.objects.filter(tipo=ConceptoCobro.RECURRENTE).first() or conceptos[0],
        "conceptos": lambda: conceptos,
        "con_recargo": lambda: {c.nombre: {"tipo": "fijo"} for c in conceptos},
        "agrupaciones": lambda: [grupo],
        "nombres": lambda: [grupo.nombre],
        "por_grupo": lambda: True,
        "con_facturas": lambda: True,
        "origen": lambda: Usuario.objects.first(),
        "otorgante": lambda: Usuario.objects.first(),
        "textos": vocabulario,
        "voc": vocabulario,
        "plantillas": lambda: list(apps.get_model("mensajes", "PlantillaMensaje").objects.all()) if apps.is_installed("mensajes") else [],
    }


def _parametros(clase):
    nombres = set()
    for base in clase.__mro__:
        if "__init__" in vars(base):
            for nombre, p in inspect.signature(base.__init__).parameters.items():
                if p.kind is inspect.Parameter.KEYWORD_ONLY:
                    nombres.add(nombre)
    return nombres


def _construir(clase, datos=None):
    recursos = _recursos()
    extra = {n: recursos[n]() for n in _parametros(clase) if n in recursos}
    for intento in (extra, {}):
        try:
            return clase(datos, **intento) if datos is not None else clase(**intento)
        except (TypeError, AttributeError, KeyError, IndexError, ValueError):
            continue
    return None


def _opciones(campo):
    valores = []
    for clave, texto in getattr(campo, "choices", ()):
        if isinstance(texto, (list, tuple)) and texto and isinstance(texto[0], (list, tuple)):
            valores += [str(k) for k, _ in texto]
        else:
            valores.append(str(getattr(clave, "value", clave)))
    return valores


def _valor_control(campo, regla, aplica):
    """Un valor del control que hace (o no) aplicar la regla; NADA si no hay."""
    valores, negar = regla["valores"], regla["negar"]
    if valores is None:
        return NADA
    buscar_dentro = aplica != negar
    if isinstance(campo, forms.BooleanField):
        marcado = buscar_dentro == (MARCADO in valores)
        return MARCADO if marcado else None
    opciones = _opciones(campo) if hasattr(campo, "choices") else []
    if opciones:
        elegidas = [o for o in opciones if (o in valores) == buscar_dentro]
        return elegidas[0] if elegidas else NADA
    if buscar_dentro:
        return valores[0] if valores else NADA
    return BASURA if BASURA not in valores else NADA


def _poner(datos, nombre, valor):
    if valor is None:
        datos.pop(nombre, None)
    else:
        datos[nombre] = valor


def _valor_valido(campo):
    if isinstance(campo, forms.BooleanField):
        return MARCADO
    if isinstance(campo, forms.ModelMultipleChoiceField):
        primero = campo.queryset.first()
        return [str(primero.pk)] if primero else [BASURA]
    if isinstance(campo, forms.ModelChoiceField):
        primero = campo.queryset.first()
        return str(primero.pk) if primero else "999999"
    if isinstance(campo, forms.MultipleChoiceField):
        opciones = [o for o in _opciones(campo) if o]
        return opciones[:1] or [BASURA]
    if isinstance(campo, forms.ChoiceField):
        opciones = [o for o in _opciones(campo) if o]
        return opciones[0] if opciones else BASURA
    if isinstance(campo, (forms.IntegerField, forms.DecimalField, forms.FloatField)):
        return "7"
    if isinstance(campo, forms.DateField):
        return datetime.date(2026, 1, 15).isoformat()
    if isinstance(campo, forms.EmailField):
        return "alguien@ejemplo.mx"
    if isinstance(campo, forms.FileField):
        return NADA
    return "Texto que no aplica"


def _base(formulario):
    """Lo que la pantalla manda tal como viene (valores iniciales de cada campo)."""
    datos = {}
    for nombre, campo in formulario.fields.items():
        if isinstance(campo, forms.FileField):
            continue
        valor = formulario[nombre].value()
        clave = formulario.add_prefix(nombre)
        if isinstance(campo, forms.BooleanField):
            if valor:
                datos[clave] = MARCADO
        elif isinstance(valor, (list, tuple)):
            datos[clave] = [str(getattr(v, "pk", v)) for v in valor]
        elif valor not in (None, ""):
            datos[clave] = str(getattr(valor, "pk", valor))
    return datos


def _evaluar(clase, datos):
    formulario = _construir(clase, datos)
    formulario.is_valid()
    return formulario


def _comparables(formulario):
    limpio = dict(getattr(formulario, "cleaned_data", {}) or {})
    return {k: (v.pk if hasattr(v, "pk") else sorted(map(str, v)) if isinstance(v, (list, tuple, set)) or hasattr(v, "model") else v) for k, v in limpio.items()}


def _revisar_clase(clase):
    """Devuelve (pares revisados, fallos)."""
    inicial = _construir(clase)
    revisados, fallos = 0, []
    for nombre, regla in declaradas(inicial).items():
        campo = inicial.fields[nombre]
        control = inicial.fields.get(regla["de"])
        if control is None:
            fallos.append(f"{clase.__name__}.{nombre}: depende de {regla['de']!r}, que no es campo del formulario")
            continue
        html = inicial.add_prefix(nombre)
        # (a) Un campo que no aplica se ignora aunque llegue lleno.
        no_aplica = _valor_control(control, regla, aplica=False)
        if no_aplica is not NADA:
            datos = _base(inicial)
            _hacer_que_aplique(datos, inicial, regla["de"])
            _poner(datos, regla["control"], no_aplica)
            datos.pop(html, None)
            vacio = _evaluar(clase, datos)
            if not vacio.aplica(nombre):
                for valor in (_valor_valido(campo), BASURA):
                    if valor is NADA or isinstance(campo, forms.BooleanField) and valor == BASURA:
                        continue
                    lleno = _evaluar(clase, {**datos, html: valor})
                    revisados += 1
                    if nombre in lleno.errors:
                        fallos.append(f"{clase.__name__}.{nombre}: no aplica y con {valor!r} da error {lleno.errors[nombre]}")
                    elif set(lleno.errors) != set(vacio.errors):
                        fallos.append(f"{clase.__name__}.{nombre}: no aplica y con {valor!r} cambia los errores {sorted(vacio.errors)} -> {sorted(lleno.errors)}")
                    elif _comparables(lleno) != _comparables(vacio):
                        cambiados = sorted(k for k in set(_comparables(lleno)) | set(_comparables(vacio)) if _comparables(lleno).get(k) != _comparables(vacio).get(k))
                        fallos.append(f"{clase.__name__}.{nombre}: no aplica y con {valor!r} cambia lo limpio en {cambiados}")
        # (b) Uno que sí aplica y es obligatorio, vacío, da error.
        si_aplica = _valor_control(control, regla, aplica=True)
        if campo.required and si_aplica is not NADA:
            datos = _base(inicial)
            _hacer_que_aplique(datos, inicial, nombre)
            datos.pop(html, None)
            vacio = _evaluar(clase, datos)
            if vacio.aplica(nombre):
                revisados += 1
                if nombre not in vacio.errors:
                    fallos.append(f"{clase.__name__}.{nombre}: aplica, es obligatorio y vacío no da error")
    return revisados, fallos


@pytest.mark.django_db
def test_p7_todo_formulario_con_dependencias_ignora_lo_que_no_aplica_y_exige_lo_que_si(personas):
    from pruebas.libro_ayudas import preparar_conceptos

    preparar_conceptos()
    _fijar("facturas_activas", 1)
    clases = _clases_con_dependencias()
    revisados, fallos, sin_construir = 0, [], []
    for clase in clases:
        if _construir(clase) is None:
            sin_construir.append(f"{clase.__module__}.{clase.__name__}")
            continue
        cuantos, malos = _revisar_clase(clase)
        revisados += cuantos
        fallos += malos
    if sin_construir:
        warnings.warn(f"P7 no pudo construir (falta contexto general): {sin_construir}")
    assert len(clases) >= 20 and revisados >= 40, (len(clases), revisados)
    assert not fallos, fallos


# Formularios que el contrato (C1) nombra: deben quedar en el recorrido de arriba, con la elección que nombra.
NOMBRADOS = (
    ("inventario.formularios", "FormularioRegistro", None, None),
    ("inventario.formularios", "FormularioVenta", None, "modo"),
    ("mensajes.formularios", "FormularioAviso", "dias", "momento"),
    ("transferencias.formularios", "FormularioTransferencia", None, None),
)


@pytest.mark.django_db
def test_p7_los_formularios_que_nombra_el_contrato_declaran_su_dependencia(personas):
    faltan = []
    for modulo, nombre, campo, control in NOMBRADOS:
        clase = getattr(importlib.import_module(modulo), nombre)
        if not issubclass(clase, ConDependencias):
            faltan.append(f"{nombre}: no usa ConDependencias")
            continue
        reglas = declaradas(_construir(clase))
        if not reglas:
            faltan.append(f"{nombre}: no declara ninguna dependencia")
        elif campo and (campo not in reglas or reglas[campo]["de"] != control):
            faltan.append(f"{nombre}: «{campo}» no depende de «{control}»")
        elif control and not campo and not any(r["de"] == control for r in reglas.values()):
            faltan.append(f"{nombre}: ningún campo depende de «{control}»")
    alta = _formulario_alta()
    if getattr(alta.fields["familia_nueva"], "depende", None) is None and getattr(alta.fields["familia"], "depende", None) is None:
        faltan.append("FormularioAlta: «familia» y «familia_nueva» no declaran dependencia")
    assert clases_en_recorrido(), "El recorrido general no encontró formularios"
    assert not faltan, faltan


def clases_en_recorrido():
    return _clases_con_dependencias()


# ---------------------------------------------------------------- P8

LIMITE_PANTALLAS = 700
NO_SEGUIR = ("salir", "descargar", ".csv", ".pdf", ".json", ".xlsx", ".zip", "exportar", "respaldos/clave")


def _enlaces(html, actual):
    import re

    for destino in re.findall(r'href="([^"#]+)"', html):
        destino = destino.replace("&amp;", "&")
        completo = urljoin(actual, destino)
        partes = urlsplit(completo)
        if partes.netloc not in ("", "testserver") or not partes.path.startswith("/"):
            continue
        yield partes.path + (f"?{partes.query}" if partes.query else "")


def _datos_para_recorrer(c):
    """Lo mínimo para que existan pantallas de detalle: un titular, un pago en efectivo, un retiro y una venta."""
    from caja import retiros
    from caja.models import Caja, MotivoRetiro, Turno
    from caja.servicios import abrir_turno
    from cobros import libro
    from cobros.models import Pago
    from cuentas.models import Rol, Usuario
    from pruebas.conftest import nuevo_usuario
    from solicitudes import motor
    from titulares.servicios import crear_titular

    jefa = Usuario.objects.get(usuario="jefa")
    sup = nuevo_usuario("supervisor", Rol.objects.get(nombre="Supervisión"))
    titular = crear_titular(jefa, {"nombre": "Ana", "apellidos": "Ficticia"}, contacto={"nombre": "Responsable", "valores": {}}, conceptos=[])
    motor.ejecutar("alta", sup, titular)
    turno = abrir_turno(jefa, Caja.objects.filter(activa=True).first(), 0, piezas={"10000": 2, "5000": 2})
    turno = Turno.objects.get(usuario=jefa, estado=Turno.ABIERTO)
    libro.registrar_pago(titular, 35000, Pago.EFECTIVO, jefa, turno=turno, piezas={"recibidas": {"50000": 1}, "cambio": {"10000": 1, "5000": 1}})
    resultado = retiros.registrar_retiro(jefa, 5000, MotivoRetiro.objects.filter(activo=True).first(), "Insumos", {"5000": 1})
    if getattr(resultado, "solicitud", None) is not None:
        motor.aprobar(resultado.solicitud, sup)


@pytest.mark.django_db
def test_p8_en_toda_pantalla_cada_dependencia_nombra_un_campo_del_mismo_formulario_y_opciones_que_existen():
    malos = []

    def revisar(paso, respuesta):
        if respuesta.status_code == 200 and "text/html" in respuesta.get("Content-Type", ""):
            malos.extend(f"asistente:{paso}: {m}" for m in problemas_de_dependencias(respuesta.content.decode()))

    c = recorrer_asistente("escuela", al_ver=revisar)
    _datos_para_recorrer(c)
    vistas, pendientes, vistos = 0, deque([reverse("inicio")]), set()
    from pruebas.test_formularios_adaptables import rutas_sin_argumentos

    for nombre in rutas_sin_argumentos():
        if not nombre.startswith("asistente:") and nombre != "salir":
            pendientes.append(reverse(nombre))
    while pendientes and vistas < LIMITE_PANTALLAS:
        ruta = pendientes.popleft()
        if ruta in vistos or any(n in ruta for n in NO_SEGUIR):
            continue
        vistos.add(ruta)
        respuesta = c.get(ruta)
        if respuesta.status_code != 200 or "text/html" not in respuesta.get("Content-Type", ""):
            continue
        vistas += 1
        html = respuesta.content.decode()
        malos.extend(f"{ruta}: {m}" for m in problemas_de_dependencias(html))
        pendientes.extend(e for e in _enlaces(html, ruta) if e not in vistos)
    assert vistas > 60, vistas
    assert not malos, malos[:40]
