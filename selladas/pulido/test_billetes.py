"""P1 y P2 del contrato 22: billetes y monedas en todo movimiento de efectivo, sobre instalación de fábrica con cada plantilla."""
import re

import pytest
from django.urls import reverse
from django.utils import timezone

from caja import piezas as control_piezas
from caja import retiros as servicio_retiros
from caja import servicios as caja
from caja.models import Caja, MotivoRetiro, RetiroCaja, Traslado, Turno
from cobros import libro
from cobros.models import ConceptoCobro, Pago
from configuracion.models import Parametro, parametro
from cuentas.models import PermisoRol, Rol
from inventario import servicios as inventario
from inventario.models import Articulo, Conteo, Venta
from pruebas.conftest import cliente, nuevo_usuario
from solicitudes import motor
from solicitudes.models import Solicitud
from titulares.models import Titular
from titulares.servicios import crear_titular

from .ayudas import PLANTILLAS, dinero, formulario, piezas_de, pide_piezas, recorrer_asistente, sin_5xx, sin_prefijos

FONDO = {"f_10000": "2", "f_5000": "2", "f_2000": "5", "f_1000": "5", "f_500": "4"}  # 520.00
PRECIO = 12000


# ---------------------------------------------------------------- preparación


def _instalar(plantilla, al_ver=None):
    direccion = recorrer_asistente(plantilla, al_ver=al_ver)
    operacion, supervision = Rol.objects.get(nombre="Operación"), Rol.objects.get(nombre="Supervisión")
    # Solo se aseguran los permisos que cada movimiento necesita para poder atacarlo; no se quita ninguno.
    PermisoRol.objects.get_or_create(rol=supervision, permiso="recibir_efectivo")
    PermisoRol.objects.get_or_create(rol=operacion, permiso="devolver_articulos")
    op, op2, sup = nuevo_usuario("cajero", operacion), nuevo_usuario("cajero2", operacion), nuevo_usuario("supervisor", supervision)
    titular = crear_titular(op, {"nombre": "Ana", "apellidos": "Ficticia"}, contacto={"nombre": "Responsable", "valores": {}}, conceptos=[])
    motor.ejecutar("alta", sup, titular)
    titular.refresh_from_db()
    assert titular.estado == Titular.ACTIVO
    return {"plantilla": plantilla, "dir": direccion, "op": op, "op2": op2, "sup": sup, "c_op": cliente(op), "c_op2": cliente(op2), "c_sup": cliente(sup), "titular": titular}


def _caja_libre():
    ocupadas = Turno.objects.filter(estado=Turno.ABIERTO).values("caja")
    libre = Caja.objects.filter(activa=True).exclude(pk__in=ocupadas).first()
    return libre or Caja.objects.create(nombre="Caja de prueba")


def _datos_abrir(c):
    datos = sin_prefijos(formulario(c.get(reverse("caja:inicio")), "apertura"), "f_")
    datos.update({"apertura": "efectivo", "caja": str(_caja_libre().pk)})
    return datos


def _abrir(n, usuario="op"):
    c = n[f"c_{usuario}"]
    sin_5xx(c.post(reverse("caja:abrir"), {**_datos_abrir(c), **FONDO}))
    return Turno.objects.get(usuario=n[usuario], estado=Turno.ABIERTO)


def _con_efectivo(n):
    turno = _abrir(n)
    pago = libro.registrar_pago(n["titular"], 35000, Pago.EFECTIVO, n["op"], turno=turno, piezas={"recibidas": {"50000": 1}, "cambio": {"10000": 1, "5000": 1}})
    return turno, pago


def _cerrar_cuadrado(n, turno):
    caja.primer_conteo(turno, n["op"], control_piezas.existencias(turno), "", None)
    turno.refresh_from_db()
    assert not turno.abierto


def _aprobar_si_hace_falta(n, resultado):
    solicitud = getattr(resultado, "solicitud", None)
    if solicitud is not None:
        motor.aprobar(solicitud, n["sup"])


def _articulo_con_existencias(n):
    concepto = ConceptoCobro.objects.filter(tipo=ConceptoCobro.POR_EVENTO).first() or ConceptoCobro.objects.first()
    articulo = Articulo.objects.create(clave="ART-22", nombre="Artículo ficticio", precio=PRECIO, concepto=concepto)
    conteo = inventario.subir_conteo({articulo.pk: 10}, n["op"], Conteo.PANTALLA)
    motor.aprobar(conteo.solicitud, n["sup"])
    return articulo


def _venta_publico_hasta_confirmar(n, articulo, recibidas):
    c = n["c_op"]
    ruta = reverse("inventario:vender_publico")
    cantidad = {f"cantidad_{articulo.pk}": "1"}
    pagina = c.post(ruta, {**formulario(c.get(ruta), "ficha_envio"), **cantidad})
    pide_piezas(pagina, "r_")
    envio = formulario(pagina, "paso")
    envio.update({**cantidad, **recibidas})
    cambio = c.post(ruta, envio)
    sin_5xx(cambio)
    confirmar = formulario(cambio, "paso")
    confirmar.update(cantidad)
    return ruta, confirmar


def _cobro_hasta_confirmar(n, importe="350", recibidas=None):
    c = n["c_op"]
    ruta = reverse("cobros:cobrar", args=[n["titular"].pk])
    pagina = c.get(ruta)
    paso_importe = c.post(ruta, {**formulario(pagina, "importe"), "importe": importe})
    pide_piezas(paso_importe, "r_")
    envio = formulario(paso_importe, "paso")
    envio.update(recibidas or {"r_50000": "1"})
    paso_cambio = c.post(ruta, envio)
    sin_5xx(paso_cambio)
    confirmar = formulario(paso_cambio, "paso")
    assert confirmar.get("paso") == "confirmar", confirmar.get("paso")
    return ruta, confirmar


def _sin_mover(c, ruta, datos, caso):
    antes = dinero()
    respuesta = c.post(ruta, datos)
    sin_5xx(respuesta)
    despues = dinero()
    assert despues == antes, f"{caso}: el servidor aceptó el envío y movió dinero: {_cambios(antes, despues)}"


def _se_mueve(c, ruta, datos, caso):
    antes = dinero()
    respuesta = c.post(ruta, datos)
    sin_5xx(respuesta)
    assert dinero() != antes, f"Control ({caso}): con las piezas correctas tampoco se registró nada; la prueba no demostraría nada"


def _cambios(antes, despues):
    return {k: (antes[k], despues[k]) for k in antes if antes[k] != despues[k]}


# ---------------------------------------------------------------- P1


@pytest.mark.django_db
@pytest.mark.parametrize("plantilla", PLANTILLAS)
def test_p1_de_fabrica_el_control_esta_encendido_y_cobrar_sin_piezas_no_crea_pago(plantilla):
    pantallas = {}
    n = _instalar(plantilla, al_ver=lambda paso, r: pantallas.__setitem__(paso, r.content.decode()))
    assert re.search(r'<input[^>]*name="control_denominaciones"[^>]*checked|<input[^>]*checked[^>]*name="control_denominaciones"', pantallas["caja"]), f"{plantilla}: el asistente no trae «control de billetes» marcado"
    assert parametro("control_denominaciones") == 1, f"{plantilla}: control_denominaciones no quedó encendido"
    assert control_piezas.activo() and control_piezas.denominaciones()
    _abrir(n)

    ruta, confirmar = _cobro_hasta_confirmar(n)
    pagos = Pago.objects.count()
    for caso, datos in (("sin piezas", sin_prefijos(confirmar, "r_", "c_")), ("solo el importe", {"paso": "confirmar", "importe": confirmar.get("importe", ""), "ficha": confirmar.get("ficha", "")})):
        sin_5xx(n["c_op"].post(ruta, datos))
        assert Pago.objects.count() == pagos, f"{plantilla}: cobrar en efectivo {caso} creó un pago"
    respuesta = n["c_op"].post(ruta, confirmar)
    sin_5xx(respuesta)
    assert Pago.objects.count() == pagos + 1, f"{plantilla}: con piezas que suman no se registró el pago"
    assert Pago.objects.order_by("-id").first().importe == 35000


# ---------------------------------------------------------------- P2


def _caso_abrir(n):
    c = n["c_op2"]
    ruta = reverse("caja:abrir")
    datos = _datos_abrir(c)
    _sin_mover(c, ruta, datos, "abrir turno sin piezas")
    _sin_mover(c, ruta, {**datos, "fondo_inicial": "520"}, "abrir turno con importe y sin piezas")
    _se_mueve(c, ruta, {**datos, **FONDO}, "abrir turno")


def _caso_cobro(n):
    _abrir(n)
    ruta, confirmar = _cobro_hasta_confirmar(n)
    c = n["c_op"]
    _sin_mover(c, ruta, sin_prefijos(confirmar, "r_", "c_"), "cobro sin piezas")
    cortas = {**sin_prefijos(confirmar, "r_", "c_"), "r_20000": "1"}
    _sin_mover(c, ruta, cortas, "cobro con piezas recibidas que no alcanzan")
    _se_mueve(c, ruta, confirmar, "cobro")


def _caso_cambio(n):
    _abrir(n)
    ruta, confirmar = _cobro_hasta_confirmar(n)
    c = n["c_op"]
    _sin_mover(c, ruta, sin_prefijos(confirmar, "c_"), "cobro con cambio sin piezas")
    _sin_mover(c, ruta, {**sin_prefijos(confirmar, "c_"), "c_10000": "1"}, "cobro con cambio que no suma la diferencia")
    _se_mueve(c, ruta, confirmar, "cobro con cambio")


def _caso_venta_publico(n):
    _abrir(n)
    articulo = _articulo_con_existencias(n)
    ruta, confirmar = _venta_publico_hasta_confirmar(n, articulo, {"r_20000": "1"})
    c = n["c_op"]
    _sin_mover(c, ruta, sin_prefijos(confirmar, "r_", "c_"), "venta al público sin piezas")
    _sin_mover(c, ruta, {**sin_prefijos(confirmar, "r_", "c_"), "r_10000": "1"}, "venta al público con piezas que no alcanzan")
    _sin_mover(c, ruta, {**sin_prefijos(confirmar, "c_"), "c_2000": "1"}, "venta al público con cambio que no suma")
    _se_mueve(c, ruta, confirmar, "venta al público")


def _caso_retiro(n):
    _con_efectivo(n)
    c = n["c_op"]
    ruta = reverse("caja:retiro_nuevo")
    pide_piezas(c.get(ruta), "p_")
    datos = sin_prefijos(formulario(c.get(ruta), "importe"), "p_")
    datos.update({"importe": "50", "nota": "Insumos", "motivo": str(MotivoRetiro.objects.filter(activo=True).first().pk)})
    _sin_mover(c, ruta, datos, "retiro sin piezas")
    _sin_mover(c, ruta, {**datos, "p_2000": "1"}, "retiro con piezas que no suman")
    _se_mueve(c, ruta, {**datos, "p_5000": "1"}, "retiro")


def _caso_reversion_de_retiro(n):
    _con_efectivo(n)
    motivo = MotivoRetiro.objects.filter(activo=True).first()
    resultado = servicio_retiros.registrar_retiro(n["op"], 5000, motivo, "Insumos", {"5000": 1})
    _aprobar_si_hace_falta(n, resultado)
    retiro = RetiroCaja.objects.get()
    c = n["c_op"]
    ruta = reverse("caja:retiro_revertir", args=[retiro.pk])
    pide_piezas(c.get(ruta), "p_")
    datos = {"motivo": "El gasto no se hizo"}
    _sin_mover(c, ruta, datos, "reversión de retiro sin piezas")
    _sin_mover(c, ruta, {**datos, "p_2000": "1"}, "reversión de retiro con piezas que no suman")
    _se_mueve(c, ruta, {**datos, "p_5000": "1"}, "reversión de retiro")


def _caso_entrega(n):
    turno, _ = _con_efectivo(n)
    _cerrar_cuadrado(n, turno)
    c = n["c_op"]
    ruta = reverse("caja:entrega")
    pide_piezas(c.get(ruta), "p_")
    datos = {"destino": str(n["sup"].pk), "importe": "50", "nota": "Entrega ficticia"}
    _sin_mover(c, ruta, datos, "entrega sin piezas")
    _sin_mover(c, ruta, {**datos, "p_2000": "1"}, "entrega con piezas que no suman")
    _se_mueve(c, ruta, {**datos, "p_5000": "1"}, "entrega")


def _caso_confirmacion(n):
    turno, _ = _con_efectivo(n)
    _cerrar_cuadrado(n, turno)
    traslado = caja.entregar(n["op"], n["sup"], 5000, "", piezas={"5000": 1})
    c = n["c_sup"]
    ruta = reverse("caja:confirmar", args=[traslado.pk])
    pide_piezas(c.get(ruta), "p_")
    _sin_mover(c, ruta, {"importe": "50"}, "confirmación sin piezas")
    _sin_mover(c, ruta, {"importe": "50", "p_2000": "1"}, "confirmación con piezas que no suman")
    assert Traslado.objects.get(pk=traslado.pk).estado == Traslado.PENDIENTE
    _se_mueve(c, ruta, {"p_5000": "1"}, "confirmación")


def _caso_deposito(n):
    from banco.models import CuentaBancaria

    turno, _ = _con_efectivo(n)
    _cerrar_cuadrado(n, turno)
    c = n["c_op"]
    ruta = reverse("caja:deposito")
    pide_piezas(c.get(ruta), "p_")
    cuenta = CuentaBancaria.objects.filter(activa=True).first()
    assert cuenta is not None, "El asistente con datos de pago no dejó cuenta bancaria"
    datos = {"cuenta": str(cuenta.pk), "importe": "50", "fecha": timezone.localdate().isoformat(), "referencia": "DEP-22-0001"}
    _sin_mover(c, ruta, datos, "depósito sin piezas")
    _sin_mover(c, ruta, {**datos, "p_2000": "1"}, "depósito con piezas que no suman")
    _se_mueve(c, ruta, {**datos, "p_5000": "1"}, "depósito")


def _caso_reversion_de_pago(n):
    turno = _abrir(n)
    pago = libro.registrar_pago(n["titular"], 35000, Pago.EFECTIVO, n["op"], turno=turno, piezas={"recibidas": {"20000": 1, "10000": 1, "5000": 1}, "cambio": {}})
    c = n["c_op"]
    ruta = reverse("cobros:revertir", args=[pago.pk])
    pide_piezas(c.get(ruta), "p_")
    datos = {"motivo": "Pago equivocado"}
    _sin_mover(c, ruta, datos, "reversión de pago en efectivo sin piezas")
    _sin_mover(c, ruta, {**datos, "p_20000": "1"}, "reversión de pago en efectivo con piezas que no suman")
    _se_mueve(c, ruta, {**datos, **piezas_de(pago.importe, "p_", [20000, 10000, 5000])}, "reversión de pago")


def _caso_devolucion(n):
    Parametro.objects.update_or_create(clave="devoluciones_inventario", defaults={"valor": "1"})
    _abrir(n)
    articulo = _articulo_con_existencias(n)
    ruta_venta, confirmar = _venta_publico_hasta_confirmar(n, articulo, {"r_10000": "1", "r_2000": "1"})
    sin_5xx(n["c_op"].post(ruta_venta, confirmar))
    venta = Venta.objects.get()
    assert venta.pago is not None and venta.pago.medio == Pago.EFECTIVO
    renglon = venta.renglones.get()
    c = n["c_op"]
    ruta = reverse("inventario:devolver_venta", args=[venta.pk])
    pide_piezas(c.get(ruta), "p_")
    datos = {"medio": "efectivo", "motivo": "No le quedó", f"cantidad_{renglon.pk}": "1"}
    _sin_mover(c, ruta, datos, "devolución de artículos en efectivo sin piezas")
    _sin_mover(c, ruta, {**datos, "p_2000": "1"}, "devolución de artículos en efectivo con piezas que no suman")
    _se_mueve(c, ruta, {**datos, "p_10000": "1", "p_2000": "1"}, "devolución de artículos")


def _caso_cierre(n):
    # Supuesto (hueco reportado): en cierre y reconteo no hay importe que sumar; «sin piezas» es un envío sin ninguna casilla d_
    # (no unas casillas en cero, que es un conteo legítimo de una caja vacía).
    turno, _ = _con_efectivo(n)
    c = n["c_op"]
    ruta = reverse("caja:cerrar", args=[turno.pk])
    pide_piezas(c.get(ruta), "d_")
    _sin_mover(c, ruta, {"nota": ""}, "cierre sin piezas")
    _se_mueve(c, ruta, {"nota": "", **{f"d_{v}": str(k) for v, k in control_piezas.existencias(turno).items()}}, "cierre")
    assert not Turno.objects.get(pk=turno.pk).abierto


def _caso_reconteo(n):
    turno, _ = _con_efectivo(n)
    c = n["c_op"]
    ceros = {nombre: "0" for nombre in formulario(c.get(reverse("caja:cerrar", args=[turno.pk])), "nota") if nombre.startswith("d_")}
    primera = c.post(reverse("caja:cerrar", args=[turno.pk]), {"nota": "", **ceros})
    assert primera.status_code == 302 and primera.url == reverse("caja:reconteo", args=[turno.pk]), "Un primer conteo que no coincide no llevó al reconteo"
    ruta = reverse("caja:reconteo", args=[turno.pk])
    pide_piezas(c.get(ruta), "d_")
    _sin_mover(c, ruta, {"accion": "reconteo", "nota": "Recontado"}, "reconteo sin piezas")
    _se_mueve(c, ruta, {"accion": "reconteo", "nota": "Recontado", **{f"d_{v}": str(k) for v, k in control_piezas.existencias(turno).items()}}, "reconteo")
    assert not Turno.objects.get(pk=turno.pk).abierto


MOVIMIENTOS = {
    "abrir_turno": _caso_abrir,
    "cobro": _caso_cobro,
    "cambio": _caso_cambio,
    "venta_publico": _caso_venta_publico,
    "retiro": _caso_retiro,
    "reversion_de_retiro": _caso_reversion_de_retiro,
    "entrega": _caso_entrega,
    "confirmacion": _caso_confirmacion,
    "deposito": _caso_deposito,
    "reversion_de_pago": _caso_reversion_de_pago,
    "devolucion_de_articulos": _caso_devolucion,
    "cierre": _caso_cierre,
    "reconteo": _caso_reconteo,
}


@pytest.mark.django_db
@pytest.mark.parametrize("plantilla", PLANTILLAS)
@pytest.mark.parametrize("movimiento", list(MOVIMIENTOS))
def test_p2_cada_movimiento_de_efectivo_rechaza_sin_piezas_o_si_no_suman(movimiento, plantilla):
    n = _instalar(plantilla)
    assert control_piezas.activo()
    MOVIMIENTOS[movimiento](n)
