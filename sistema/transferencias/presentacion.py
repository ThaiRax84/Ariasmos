from datetime import timedelta

from django.utils import timezone

from configuracion.models import con_vocabulario, vocabulario
from cuentas.permisos import ve_ingresos

from .models import APLICADO, DEVUELTO, ESPERANDO, FALTA_DATO, POR_REVISAR, RECHAZADO, YA_REGISTRADO, Comprobante

DIAS = 30
MAXIMO = 200
QUE_HACER = {
    APLICADO: "El pago está comprobado y ya está en la cuenta del {titular_min}.",
    ESPERANDO: "Todavía no se refleja. Se vuelve a revisar sola; no tienes que hacer nada.",
    FALTA_DATO: "Falta un dato para comprobarlo. Vuelve a registrarla con ese dato.",
    POR_REVISAR: "El pago necesita que alguien lo revise.",
    YA_REGISTRADO: "Esta clave de rastreo ya se había usado. No se aplicó otra vez.",
    RECHAZADO: "Esta transferencia no llegó a la cuenta del negocio. No se aplicó.",
    DEVUELTO: "El banco la devolvió o la canceló. No se aplicó.",
}
CLASES = {APLICADO: "bien", ESPERANDO: "pendiente", POR_REVISAR: "por_revisar", FALTA_DATO: "por_revisar"}


def _visibles(usuario):
    desde = timezone.now() - timedelta(days=DIAS)
    filas = Comprobante.objects.filter(aviso_en__gte=desde).select_related("titular", "movimiento__pago__recibo")
    return filas if ve_ingresos(usuario) else filas.filter(creado_por=usuario)


def _recibo_de(c):
    pago = c.movimiento.pago if c.estado == APLICADO and c.movimiento_id and c.movimiento.pago_id else None
    return getattr(pago, "recibo", None)


def filas_para(usuario):
    voc = vocabulario()
    puede_elegir = usuario.tiene_permiso("ver_ingresos") and any(usuario.tiene_permiso(p) for p in ("conciliar_banco", "sugerir_conciliacion"))
    puede_recibo = usuario.tiene_permiso("ver_ingresos") and usuario.tiene_permiso("ver_titulares")
    filas = []
    for c in _visibles(usuario)[:MAXIMO]:
        sin_alumno = c.estado == POR_REVISAR and c.titular_id is None and c.movimiento_id is not None
        recibo = _recibo_de(c)
        filas.append(
            {
                "comprobante": c,
                "clase": CLASES.get(c.estado, "calma"),
                "que_paso": con_vocabulario(c.motivo or QUE_HACER[c.estado], voc),
                "elegir": c.movimiento_id if sin_alumno and puede_elegir else None,
                "recibo": recibo.pk if recibo and puede_recibo else None,
            }
        )
    return filas
