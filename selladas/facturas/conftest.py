from pruebas.conftest import (  # noqa: F401  las fixtures automáticas de pruebas/ no alcanzan esta carpeta
    ancla_temporal,
    comprobantes_temporales,
    credencial,
    limite_por_prueba,
    personas,
    pytest_configure,
    roles,
)
import re

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from cobros import libro
from cobros.models import Cargo, ConceptoCobro
from configuracion.models import Parametro
from cuentas.models import PermisoRol, Rol
from pruebas.conftest import cliente, nuevo_usuario
from pruebas.libro_ayudas import preparar_conceptos, titular_activo
from pruebas.test_fabrica import Campos

# Datos públicos de comprobación (ejemplos del SAT y de la RENAPO), no de personas reales.
RFC_EMPRESA = "EKU9003173C9"
RFC_PERSONA = "XIQB891116QE4"
RFC_DIGITO_MAL = "EKU9003173C8"
RFC_FORMA_MAL = ("EKU90031733C9X", "EKU9013173C9")
CURP_BIEN = "HEGG560427MVZRRL04"
CURP_DIGITO_MAL = "HEGG560427MVZRRL05"
CURP_FORMA_MAL = "HEGG561327MVZRRL04"

NOMBRE_FISCAL = "Comercializadora Ficticia del Valle"
CODIGO_POSTAL = "97531"
PROGRAMA = "https://facturas.ejemplo.mx/entrar"
AVISO_RFC = "Revisa el RFC: el último carácter no coincide."
FOLIO_A = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
FOLIO_B = "11111111-2222-4333-8444-555555555555"

FISCALES = ("hacer_facturas", "administrar_facturas")


def fijar(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": str(valor)})


def ruta(nombre, *args, **consulta):
    url = reverse(f"facturas:{nombre}", args=args)
    if consulta:
        url += "?" + "&".join(f"{k}={v}" for k, v in consulta.items())
    return url


def _usuario_con(nombre, permisos, nivel):
    rol = Rol.objects.create(nombre=f"Rol {nombre}", nivel=nivel)
    PermisoRol.objects.bulk_create([PermisoRol(rol=rol, permiso=p) for p in sorted(permisos)])
    return nuevo_usuario(nombre, rol, con_totp=False)


@pytest.fixture
def gente(personas):
    cache.clear()
    preparar_conceptos()
    fijar("facturas_activas", 1)
    fijar("facturas_colegiaturas", 0)
    fijar("facturas_programa", PROGRAMA)
    direccion = personas["dir"].rol
    base = direccion.permisos() - set(FISCALES)
    return {
        **personas,
        # Todo lo de Dirección más los dos permisos de facturas.
        "fact": _usuario_con("facturista", base | set(FISCALES), direccion.nivel),
        # Todo lo de Dirección menos los permisos de facturas.
        "sin": _usuario_con("sinfacturas", base, direccion.nivel),
        # Hace facturas pero no ve ingresos.
        "sin_ingresos": _usuario_con("siningresos", (base - {"ver_ingresos"}) | {"hacer_facturas"}, direccion.nivel),
        # Hace facturas pero no las administra.
        "sin_admin": _usuario_con("sinadmin", base | {"hacer_facturas"}, direccion.nivel),
    }


def recibo_de(titular, quien, importe=245000, serie=None):
    return libro.registrar_pago(titular, importe, "banco", quien, serie=serie).recibo


def con_colegiatura(gente, nombre, familia=None):
    """Titular cuyo pago cubre una colegiatura (y nada más)."""
    titular = titular_activo(gente["op"], gente["sup"], nombre, familia, iniciales=())
    hoy = timezone.localdate()
    Cargo.objects.create(
        titular=titular, concepto=ConceptoCobro.objects.get(nombre="Colegiatura"), periodo=hoy.strftime("%Y-%m"),
        importe_original=250000, importe_final=250000, vencimiento=hoy, origen=Cargo.AUTOMATICO,
    )
    return titular, recibo_de(titular, gente["dir"], 250000)


def perfil(quien, familia=None, titular=None, **cambios):
    from facturas.models import PerfilFiscal

    datos = {"rfc": RFC_EMPRESA, "nombre": NOMBRE_FISCAL, "codigo_postal": CODIGO_POSTAL, "regimen": "601", "uso": "G03", "correo": ""}
    datos.update(cambios)
    return PerfilFiscal.objects.create(familia=familia, titular=titular, actualizado_por=quien, **datos)


def nivel(nombre="Primaria", rvoe="PRIM2019001"):
    from facturas.models import NivelEscolar

    objeto, _ = NivelEscolar.objects.get_or_create(nombre=nombre, defaults={"rvoe": rvoe})
    if not objeto.rvoe:
        objeto.rvoe = rvoe
        objeto.save()
    return objeto


def dato_escolar(titular, curp=CURP_BIEN):
    from facturas.models import DatoEscolar

    return DatoEscolar.objects.create(titular=titular, curp=curp, nivel=nivel())


def solicitud(recibo):
    from facturas.models import SolicitudFactura

    return SolicitudFactura.objects.filter(recibo=recibo).first()


# ---- Formularios leídos de la página -------------------------------------------------------------

def formularios(html):
    lector = Campos(None)
    lector.feed(html)
    return lector.formularios


def nombre_de(nombres, base):
    """El nombre real del campo en la página; si no aparece, el del modelo del contrato (supuesto)."""
    if base in nombres:
        return base
    candidatos = [n for n in nombres if re.search(rf"(^|[_\-.]){re.escape(base)}$", n)]
    return candidatos[0] if len(candidatos) == 1 else base


def rellenar(html, valores, con="rfc"):
    """Toma el formulario POST que contiene el campo `con` (con sus valores ya puestos) y aplica `valores` con los nombres de la página."""
    elegido = {"datos": {}, "nombres": set()}
    for formulario in formularios(html):
        if nombre_de(formulario["nombres"], con) in formulario["nombres"]:
            elegido = formulario
            break
    datos = {k: v for k, v in elegido["datos"].items() if k != "csrfmiddlewaretoken"}
    for base, valor in valores.items():
        nombre = nombre_de(elegido["nombres"], base)
        if valor is None:
            datos.pop(nombre, None)
        else:
            datos[nombre] = valor
    return datos


def fiscales(rfc=RFC_EMPRESA, **otros):
    valores = {"rfc": rfc, "nombre": NOMBRE_FISCAL, "codigo_postal": CODIGO_POSTAL, "regimen": "601", "uso": "G03", "correo": "compras@ejemplo.mx"}
    valores.update(otros)
    return valores


def guardar_datos(c, recibo, **valores):
    url = ruta("del_recibo", recibo.pk)
    pagina = c.get(url).content.decode()
    datos = rellenar(pagina, {**fiscales(), **valores})
    datos["accion"] = "guardar_datos"
    return c.post(url, datos)


def accion(c, recibo, que, **extra):
    url = ruta("del_recibo", recibo.pk)
    datos = {"accion": que}
    if extra:
        pagina = c.get(url).content.decode()
        datos.update(rellenar(pagina, extra, con=next(iter(extra))))
        datos["accion"] = que
    return c.post(url, datos)


def entrar(usuario, reingreso=True):
    return cliente(usuario, reingreso=reingreso)
