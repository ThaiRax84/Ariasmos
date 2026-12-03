import pytest

from caja import piezas as control_piezas
from caja import retiros
from caja.models import Caja, MotivoRetiro, MovimientoPiezas, RetiroCaja
from caja.servicios import ErrorCaja, abrir_turno
from cobros import libro
from cobros.models import Pago, ReversionPago
from configuracion.models import Parametro
from inventario import servicios as inventario
from inventario.models import Devolucion
from solicitudes import motor
from solicitudes.models import Solicitud

from .libro_ayudas import preparar_conceptos, surtir_caja, titular_activo, turno_de
from .test_inventario import base as base_inventario  # noqa: F401


@pytest.fixture
def caja_con_cobro(personas):
    preparar_conceptos()
    for clave, valor in (("tope_retiro_individual", 1000000), ("tope_retiros_periodo", 3000000), ("maximo_retiros_periodo", 20), ("periodo_retiros", "dia")):
        Parametro.objects.update_or_create(clave=clave, defaults={"valor": str(valor)})
    ana = titular_activo(personas["op"], personas["sup"], "Ana")
    turno = turno_de(personas["op"])
    libro.registrar_pago(ana, 200000, Pago.EFECTIVO, personas["op"], turno=turno, piezas={"recibidas": {"100000": 2}, "cambio": {}})
    return personas, ana, turno


def sin_negativos(turno):
    assert all(cantidad >= 0 for cantidad in control_piezas.existencias(turno).values())


def test_retiro_con_billetes_que_no_hay_se_rechaza_y_con_los_que_hay_pasa(caja_con_cobro):
    personas, _, turno = caja_con_cobro
    motivo = MotivoRetiro.objects.get(nombre="Compra de insumos")
    with pytest.raises(ErrorCaja, match="La caja no tiene esos billetes: de \\$200.00"):
        retiros.registrar_retiro(personas["op"], 30000, motivo, piezas={"20000": 1, "10000": 1})
    assert not RetiroCaja.objects.exists()
    sin_negativos(turno)
    assert retiros.registrar_retiro(personas["op"], 100000, motivo, piezas={"100000": 1}).retiro is not None
    sin_negativos(turno)


def test_cambio_con_lo_recibido_en_el_mismo_cobro_pasa_y_con_lo_que_no_hay_se_rechaza(caja_con_cobro):
    personas, ana, turno = caja_con_cobro
    libro.registrar_pago(ana, 5000, Pago.EFECTIVO, personas["op"], turno=turno, piezas={"recibidas": {"5000": 2}, "cambio": {"5000": 1}})
    cuenta = Pago.objects.count()
    with pytest.raises(libro.ErrorLibro, match="La caja no tiene esos billetes: de \\$20.00"):
        libro.registrar_pago(ana, 15000, Pago.EFECTIVO, personas["op"], turno=turno, piezas={"recibidas": {"20000": 1}, "cambio": {"2000": 2, "1000": 1}})
    assert Pago.objects.count() == cuenta
    sin_negativos(turno)


def test_devolucion_de_un_pago_con_billetes_que_no_hay_se_rechaza(caja_con_cobro):
    personas, ana, turno = caja_con_cobro
    pago = libro.registrar_pago(ana, 50000, Pago.EFECTIVO, personas["op"], turno=turno, piezas={"recibidas": {"50000": 1}, "cambio": {}})
    with pytest.raises(libro.ErrorLibro, match="La caja no tiene esos billetes: de \\$200.00"):
        libro.revertir_pago(pago, "error", personas["sup"], turno=turno, piezas={"20000": 2, "10000": 1})
    assert not ReversionPago.objects.exists()
    sin_negativos(turno)
    libro.revertir_pago(pago, "error", personas["sup"], turno=turno, piezas={"50000": 1})
    assert ReversionPago.objects.count() == 1
    sin_negativos(turno)


def test_devolucion_de_articulos_con_billetes_que_no_hay_se_rechaza(base_inventario):  # noqa: F811
    personas, ana, _, cuaderno = base_inventario
    turno_op = turno_de(personas["op"])
    libro.registrar_pago(ana, 50000, Pago.EFECTIVO, personas["op"], turno=turno_op, piezas={"recibidas": {"50000": 1}, "cambio": {}})
    turno_sup = turno_de(personas["sup"], "Caja 2")
    venta = inventario.vender_publico([(cuaderno.pk, 1)], personas["sup"], turno_sup, "k" * 20, piezas={"recibidas": {"5000": 1}, "cambio": {}})
    renglon = venta.renglones.get()
    with pytest.raises(inventario.ErrorInventario, match="La caja no tiene esos billetes: de \\$10.00"):
        inventario.solicitar_efectivo(venta, {renglon.pk: [1, True]}, personas["op"], "x", piezas={"1000": 5})
    assert not Solicitud.objects.filter(accion="devolucion_efectivo").exists()
    surtir_caja(turno_op, personas["op"])
    inventario.solicitar_efectivo(venta, {renglon.pk: [1, True]}, personas["op"], "x", piezas={"1000": 5})
    motor.aprobar(Solicitud.objects.get(accion="devolucion_efectivo"), personas["dir"])
    assert Devolucion.objects.count() == 1
    sin_negativos(turno_op)


def test_aprobar_un_retiro_que_ya_no_cabe_lo_deja_pendiente(caja_con_cobro):
    personas, _, turno = caja_con_cobro
    Parametro.objects.update_or_create(clave="tope_retiro_individual", defaults={"valor": "10000"})
    surtir_caja(turno, personas["op"])
    motivo = MotivoRetiro.objects.get(nombre="Compra de insumos")
    resultado = retiros.registrar_retiro(personas["op"], 30000, motivo, piezas={"20000": 1, "10000": 1})
    solicitud = resultado.solicitud
    control_piezas.registrar(turno, personas["op"], MovimientoPiezas.TRASLADO, {"20000": 20}, -1)
    with pytest.raises(motor.ErrorSolicitud, match="La caja no tiene esos billetes: de \\$200.00"):
        motor.aprobar(solicitud, personas["sup"])
    solicitud.refresh_from_db()
    assert solicitud.estado == Solicitud.PENDIENTE and not RetiroCaja.objects.exists()


def test_turno_abierto_sin_billetes_no_se_comprueba_por_billete(personas):
    turno = abrir_turno(personas["op"], Caja.objects.get_or_create(nombre="Caja 1")[0], 50000)
    control_piezas.exigir_en_caja(turno, {"20000": 3})
