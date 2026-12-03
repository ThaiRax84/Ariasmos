from datetime import date

from django.urls import reverse

from banco.models import Banco, CuentaBancaria
from caja import piezas as control_piezas
from caja.models import Arqueo, ConteoArqueo, MotivoRetiro, MovimientoPiezas, RetiroCaja, ReversionRetiro, Traslado, Turno
from cobros.models import ConceptoCobro, Pago, ReversionPago
from inventario import servicios as inventario
from inventario.models import Articulo, Conteo, Devolucion, Venta
from solicitudes import motor
from solicitudes.models import Solicitud

from .conftest import cliente
from .libro_ayudas import campos_piezas
from .test_fabrica import _aprobar, _cobrar, _titular, fabrica, formulario, pide_piezas, sin_5xx, solo_piezas  # noqa: F401

MODELOS = (Pago, ReversionPago, RetiroCaja, ReversionRetiro, Traslado, Solicitud, MovimientoPiezas, ConteoArqueo, Arqueo, Turno, Venta, Devolucion)


def huella():
    return tuple(modelo.objects.count() for modelo in MODELOS)


def rechaza(cliente_, ruta, datos):
    antes = huella()
    sin_5xx(cliente_.post(ruta, datos))
    assert huella() == antes, ruta


def sin_ni_con_mal(cliente_, ruta, base, piezas_buenas, importe):
    rechaza(cliente_, ruta, base)
    rechaza(cliente_, ruta, {**base, **campos_piezas(importe - 100)})
    return cliente_.post(ruta, {**base, **piezas_buenas})


def test_todo_movimiento_de_efectivo_exige_billetes_en_cada_plantilla(fabrica):  # noqa: F811
    op, sup = cliente(fabrica["op"]), cliente(fabrica["sup"])
    ana = _titular(fabrica)

    pagina = op.get(reverse("caja:inicio"))
    pide_piezas(pagina, "f_")
    abrir = formulario(pagina, "apertura")
    rechaza(op, reverse("caja:abrir"), solo_piezas(abrir, "f_"))
    sin_5xx(op.post(reverse("caja:abrir"), {**abrir, "apertura": "efectivo", "f_10000": "2", "f_5000": "2", "f_2000": "5", "f_1000": "5", "f_500": "4"}))
    turno = Turno.objects.get(usuario=fabrica["op"], estado=Turno.ABIERTO)
    assert turno.fondo_inicial == 47000

    concepto = ConceptoCobro.objects.first()
    articulo = Articulo.objects.create(clave="ART-1", nombre="Artículo de prueba", precio=12000, concepto=concepto)
    motor.aprobar(inventario.subir_conteo({articulo.pk: 10}, fabrica["op"], Conteo.PANTALLA).solicitud, fabrica["sup"])

    pago = _cobrar(op, ana, "350", {"r_50000": "1"})

    ruta = reverse("inventario:vender_publico")
    pagina = op.post(ruta, {**formulario(op.get(ruta), "ficha_envio"), f"cantidad_{articulo.pk}": "1"})
    envio = {**formulario(pagina, "paso"), f"cantidad_{articulo.pk}": "1", "r_20000": "1"}
    confirmar = formulario(op.post(ruta, envio), "paso")
    confirmar[f"cantidad_{articulo.pk}"] = "1"
    rechaza(op, ruta, solo_piezas(solo_piezas(confirmar, "r_"), "c_"))
    sin_5xx(op.post(ruta, confirmar))
    venta = Venta.objects.get(titular__interno=True)
    assert venta.pago is not None

    ruta = reverse("caja:retiro_nuevo")
    retiro = {**formulario(op.get(ruta), "importe"), "importe": "50", "nota": "Insumos", "motivo": MotivoRetiro.objects.filter(activo=True).first().pk}
    sin_5xx(sin_ni_con_mal(op, ruta, retiro, {"p_2000": "2", "p_1000": "1"}, 5000))
    solicitud = Solicitud.objects.filter(accion="retiro_caja").first()
    if solicitud is not None:
        _aprobar(fabrica, solicitud)
    gasto = RetiroCaja.objects.get()

    ruta = reverse("caja:retiro_revertir", args=[gasto.pk])
    pide_piezas(op.get(ruta), "p_")
    base = {**formulario(op.get(ruta), "motivo"), "motivo": "Se devolvió el gasto"}
    antes = Solicitud.objects.count()
    sin_5xx(sin_ni_con_mal(op, ruta, base, {"p_2000": "2", "p_1000": "1"}, 5000))
    assert Solicitud.objects.count() == antes + 1
    _aprobar(fabrica, Solicitud.objects.get(accion="revertir_retiro"))
    assert ReversionRetiro.objects.filter(retiro=gasto).exists()

    ruta = reverse("cobros:revertir", args=[pago.pk])
    base = {**formulario(op.get(ruta), "motivo"), "motivo": "Pago equivocado"}
    sin_5xx(sin_ni_con_mal(op, ruta, base, {"p_20000": "1", "p_10000": "1", "p_2000": "2", "p_1000": "1"}, 35000))
    _aprobar(fabrica, Solicitud.objects.get(accion="revertir_pago"))
    assert ReversionPago.objects.filter(pago=pago).exists()

    ruta = reverse("inventario:devolver_venta", args=[venta.pk])
    renglon = venta.renglones.get()
    base = {"medio": Devolucion.EFECTIVO, "motivo": "El cliente se arrepintió", f"cantidad_{renglon.pk}": "1"}
    control_piezas.registrar(turno, fabrica["op"], MovimientoPiezas.RECIBIDO, {"10000": 1, "2000": 1}, 1)
    sin_5xx(sin_ni_con_mal(op, ruta, base, {"p_10000": "1", "p_2000": "1"}, 12000))
    assert Solicitud.objects.filter(accion="devolucion_efectivo").count() == 1

    sin_5xx(op.post(reverse("caja:retiro_sin_comprobante", args=[gasto.pk]), {"motivo": "Ticket extraviado"}))
    ruta = reverse("caja:cerrar", args=[turno.pk])
    nota = {"nota": "Conteo del turno"}
    rechaza(op, ruta, nota)
    ceros = {f"d_{valor}": "0" for valor in (100000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 200, 100, 50)}
    assert op.post(ruta, {**nota, **ceros}).url == reverse("caja:reconteo", args=[turno.pk])
    assert ConteoArqueo.objects.filter(turno=turno).count() == 1

    ruta = reverse("caja:reconteo", args=[turno.pk])
    rechaza(op, ruta, {"accion": "reconteo", "nota": "Recontado"})
    conteo = {f"d_{valor}": str(cantidad) for valor, cantidad in control_piezas.existencias(turno).items()}
    assert op.post(ruta, {"accion": "reconteo", "nota": "Recontado", **conteo}).url == reverse("caja:turno", args=[turno.pk])
    assert Arqueo.objects.filter(turno=turno).exists()

    ruta = reverse("caja:entrega")
    base = {"destino": fabrica["sup"].pk, "importe": "100", "nota": "Entrega"}
    sin_5xx(sin_ni_con_mal(op, ruta, base, {"p_10000": "1"}, 10000))
    entrega = Traslado.objects.get(tipo=Traslado.ENTREGA)
    assert entrega.estado == Traslado.PENDIENTE

    ruta = reverse("caja:confirmar", args=[entrega.pk])
    rechaza(sup, ruta, {})
    rechaza(sup, ruta, {"p_5000": "1"})
    sin_5xx(sup.post(ruta, {"p_10000": "1"}))
    entrega.refresh_from_db()
    assert entrega.estado == Traslado.CONFIRMADO

    cuenta = CuentaBancaria.objects.create(banco=Banco.objects.get(clave="002"), clabe="002010077777777771", beneficiario="Negocio", principal=True)
    ruta = reverse("caja:deposito")
    base = {"cuenta": cuenta.pk, "importe": "100", "fecha": date.today().isoformat(), "referencia": "DEP-1"}
    sin_5xx(sin_ni_con_mal(sup, ruta, base, {"p_10000": "1"}, 10000))
    assert Traslado.objects.filter(tipo=Traslado.DEPOSITO).count() == 1
