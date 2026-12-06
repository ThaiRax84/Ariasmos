from django.db.models import F, Sum

from configuracion.models import parametro
from configuracion.moneda import formatear

from .models import Denominacion, MovimientoPiezas
from proyecto.captura import CampoEntero

MAXIMO_PIEZAS = 100000
SIN_BILLETES = "Se pidió sin billetes. Hay que volver a pedirla con los billetes."


class ErrorPiezas(ValueError):
    pass


def activo():
    return bool(parametro("control_denominaciones"))


def denominaciones():
    return list(Denominacion.objects.filter(activa=True))


def faltan():
    return not Denominacion.objects.filter(activa=True).exists()


def faltan_para_contar():
    return activo() and faltan()


def pantalla_faltan(request, volver=None):
    from django.shortcuts import render

    from cuentas.permisos import quienes

    contexto = {"puede_capturar": request.user.tiene_permiso("administrar_configuracion"), "quienes": quienes("administrar_configuracion"), "volver": volver}
    return render(request, "caja/faltan_denominaciones.html", contexto)


def validar(piezas):
    if piezas is None:
        return {}
    if not isinstance(piezas, dict):
        raise ErrorPiezas("Las piezas no son válidas.")
    validas = {d.valor for d in denominaciones()}
    limpio = {}
    for valor, cantidad in piezas.items():
        try:
            valor = int(valor)
        except (TypeError, ValueError):
            raise ErrorPiezas("Denominación no válida.")
        if valor not in validas:
            raise ErrorPiezas("Denominación no válida.")
        if type(cantidad) is not int or cantidad < 0 or cantidad > MAXIMO_PIEZAS:
            raise ErrorPiezas("Cantidad de piezas no válida.")
        if cantidad:
            limpio[str(valor)] = cantidad
    return dict(sorted(limpio.items(), key=lambda par: -int(par[0])))


def total(piezas):
    return sum(int(valor) * cantidad for valor, cantidad in (piezas or {}).items())


def exigir_total(piezas, importe, mensaje):
    limpio = validar(piezas)
    if total(limpio) != importe:
        raise ErrorPiezas(mensaje)
    return limpio


def exigir_al_aprobar(importe, piezas, cobro=False):
    if not activo():
        return
    try:
        if cobro:
            if not isinstance(piezas, dict):
                raise ErrorPiezas(SIN_BILLETES)
            validar_cobro(importe, piezas.get("recibidas"), piezas.get("cambio"))
        else:
            exigir_total(piezas, importe, SIN_BILLETES)
    except ErrorPiezas:
        raise ErrorPiezas(SIN_BILLETES)


def validar_cobro(importe, recibidas, cambio):
    recibidas = validar(recibidas)
    cambio = validar(cambio)
    entregado = total(recibidas)
    if entregado < importe:
        raise ErrorPiezas("Las piezas recibidas no alcanzan el importe del pago.")
    if total(cambio) != entregado - importe:
        raise ErrorPiezas("El cambio capturado debe sumar exactamente la diferencia entre lo recibido y el importe.")
    return {"recibidas": recibidas, "cambio": cambio}


def existencias(turno):
    filas = MovimientoPiezas.objects.filter(turno=turno).values("denominacion").annotate(t=Sum("piezas")).order_by("-denominacion")
    return {str(f["denominacion"]): f["t"] for f in filas if f["t"]}


def disponibles(turno, extra=None):
    reunidas = {int(v): max(c, 0) for v, c in existencias(turno).items()}
    for valor, cantidad in (extra or {}).items():
        reunidas[int(valor)] = reunidas.get(int(valor), 0) + cantidad
    return {v: c for v, c in reunidas.items() if c > 0}


def _abrio_con_billetes(turno):
    abierto = MovimientoPiezas.objects.filter(turno=turno, origen=MovimientoPiezas.APERTURA).aggregate(t=Sum(F("denominacion") * F("piezas")))["t"] or 0
    return abierto == turno.fondo_inicial


def exigir_en_caja(turno, piezas, extra=None):
    if turno is None or not piezas or not activo() or not _abrio_con_billetes(turno):
        return
    hay = disponibles(turno, extra)
    faltan = [(int(valor), hay.get(int(valor), 0)) for valor, cantidad in piezas.items() if cantidad > hay.get(int(valor), 0)]
    if faltan:
        raise ErrorPiezas("\n".join(f"La caja no tiene esos billetes: de {formatear(valor)} hay {n}. Revisa lo que capturaste." for valor, n in sorted(faltan, reverse=True)))


def registrar(turno, usuario, origen, piezas, signo, **referencias):
    filas = [
        MovimientoPiezas(turno=turno, usuario=usuario, origen=origen, denominacion=int(valor), piezas=signo * cantidad, **referencias)
        for valor, cantidad in (piezas or {}).items()
        if cantidad
    ]
    for fila in filas:
        fila.save()
    return filas


def campos(formulario, prefijo, etiqueta, requerido=False):
    nombres = []
    for denominacion in denominaciones():
        nombre = f"{prefijo}{denominacion.valor}"
        campo = CampoEntero(label=f"{etiqueta} {denominacion}", min_value=0, max_value=MAXIMO_PIEZAS, required=requerido, initial=0)
        campo.pieza = denominacion.valor
        campo.tipo_pieza = denominacion.tipo
        campo.rotulo_pieza = denominacion.get_tipo_display().lower()
        formulario.fields[nombre] = campo
        nombres.append((nombre, denominacion.valor))
    return nombres


def leer(datos, nombres):
    return {str(valor): datos.get(nombre) or 0 for nombre, valor in nombres if datos.get(nombre)}


def renglones(esperadas, contadas):
    valores = sorted({int(v) for v in list(esperadas) + list(contadas)}, reverse=True)
    filas = []
    for valor in valores:
        esperada = int(esperadas.get(str(valor), 0))
        contada = int(contadas.get(str(valor), 0))
        filas.append({"denominacion": valor, "esperadas": esperada, "contadas": contada, "diferencia": contada - esperada, "importe": (contada - esperada) * valor})
    return filas
