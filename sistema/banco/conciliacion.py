from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from auditoria.servicios import registrar
from caja.models import Traslado
from cobros import libro
from cobros.models import Pago
from configuracion.models import Negocio, hoy_negocio, parametro
from nucleo import identificacion, reparto
from configuracion.moneda import formatear
from titulares.models import Titular

from . import adaptadores, grupos, lectura
from .grupos import buscar_el_mismo, cargar, llave_de_texto, parecido, parecido_sin_titular, via_de
from .models import CuentaBancaria, Importacion, MapeoColumnas, MovimientoBancario, ReglaPagador, TopeDiarioBanco

CLASES_PDF = {
    "spei": MovimientoBancario.SPEI,
    "mismo_banco": MovimientoBancario.MISMO_BANCO,
    "efectivo": MovimientoBancario.EFECTIVO,
    "devolucion": MovimientoBancario.DEVOLUCION,
    "otro": MovimientoBancario.OTRO,
}
COBRABLES = (MovimientoBancario.SPEI, MovimientoBancario.MISMO_BANCO, MovimientoBancario.ARCHIVO)
SINONIMOS = {
    "fecha": ["fecha", "fecha operacion", "fecha de operacion", "dia", "date"],
    "descripcion": ["descripcion", "movimiento", "detalle", "descripcion del movimiento"],
    "concepto": ["concepto", "concepto de pago", "leyenda"],
    "referencia": ["referencia", "ref", "referencia numerica"],
    "abono": ["abono", "abonos", "deposito", "depositos", "ingreso", "ingresos", "credito", "entrada"],
    "cargo": ["cargo", "cargos", "retiro", "retiros", "egreso", "egresos", "debito", "salida"],
    "importe": ["importe", "monto", "cantidad"],
    "saldo": ["saldo", "saldo final"],
}
PAPELES = list(SINONIMOS)


class ErrorConciliacion(ValueError):
    pass


def _texto(valor, maximo):
    return " ".join(str(valor or "").split())[:maximo]


def _ordinales(movimientos, llave):
    vistos = Counter()
    for movimiento in movimientos:
        clave = llave(movimiento)
        movimiento["ordinal"] = vistos[clave]
        vistos[clave] += 1


def _leer_pdf(lineas, cuenta):
    if cuenta is not None:
        adaptador = adaptadores.para_cuenta(cuenta)
        if adaptador is None:
            raise ErrorConciliacion(adaptadores.sin_lector(cuenta))
        candidatos = [adaptador]
    else:
        registrados = [a for a in adaptadores.REGISTRO if CuentaBancaria.objects.filter(activa=True, tipo=CuentaBancaria.CLABE, banco__clave__in=a.bancos).exists()]
        candidatos = registrados + [a for a in adaptadores.REGISTRO if a not in registrados]
    errores = []
    for adaptador in candidatos:
        try:
            return adaptador, adaptador.leer(lineas)
        except adaptador.error as error:
            errores.append(str(error))
    if len(candidatos) == 1:
        raise ErrorConciliacion(errores[0])
    raise ErrorConciliacion(adaptadores.formato_desconocido())


def movimientos_de_pdf(lineas, cuenta=None):
    adaptador, estado = _leer_pdf(lineas, cuenta)
    encontrada = CuentaBancaria.objects.filter(tipo=CuentaBancaria.CLABE, clabe=estado.clabe).select_related("banco").first()
    if encontrada is None:
        raise ErrorConciliacion("El estado de cuenta no es de una cuenta bancaria registrada del negocio (la CLABE no coincide).")
    if cuenta is not None and encontrada.pk != cuenta.pk:
        raise ErrorConciliacion(f"El estado de cuenta es de la cuenta {encontrada}, no de la que elegiste.")
    if adaptadores.para_cuenta(encontrada) != adaptador:
        raise ErrorConciliacion(adaptadores.sin_lector(encontrada))
    cuenta = encontrada
    vistos = Counter()
    movimientos = []
    for movimiento in estado.movimientos:
        clave = (movimiento.fecha, movimiento.folio, movimiento.importe, movimiento.sentido, movimiento.rastreo)
        ordinal = vistos[clave]
        vistos[clave] += 1
        movimientos.append(
            {
                "fecha": movimiento.fecha.isoformat(),
                "folio": _texto(movimiento.folio, 40),
                "descripcion": _texto(movimiento.descripcion, 300),
                "importe": movimiento.importe,
                "saldo": movimiento.saldo,
                "sentido": MovimientoBancario.ABONO if movimiento.sentido == "abono" else MovimientoBancario.CARGO,
                "clase": CLASES_PDF.get(movimiento.clase, MovimientoBancario.OTRO),
                "hora": _texto(movimiento.hora, 8),
                "banco_origen": _texto(movimiento.banco_origen, 80),
                "cuenta_pagador": movimiento.cuenta_pagador[:18],
                "nombre_pagador": _texto(movimiento.nombre_pagador, 150),
                "rastreo": _texto(movimiento.rastreo, 40),
                "referencia": _texto(movimiento.referencia, 40),
                "concepto": _texto(movimiento.concepto, 200),
                "huella": adaptador.huella(estado.clabe, movimiento, ordinal)[:400],
            }
        )
    resumen = {
        "periodo_inicio": estado.periodo_inicio.isoformat() if estado.periodo_inicio else None,
        "periodo_fin": estado.periodo_fin.isoformat() if estado.periodo_fin else None,
        "saldo_inicial": estado.saldo_inicial,
        "saldo_final": estado.saldo_final,
        "depositos": estado.depositos,
        "retiros": estado.retiros,
    }
    return cuenta, movimientos, resumen


def proponer_columnas(filas, cuenta=None):
    encabezado = lectura.detectar_encabezado(filas, SINONIMOS)
    guardado = getattr(cuenta, "mapeo", None) if cuenta is not None else None
    titulos = [lectura.normal(c) for c in filas[encabezado]]
    if guardado is not None and guardado.mapeo.get("titulos") == titulos:
        return encabezado, dict(guardado.mapeo.get("columnas", {}))
    propuesta = lectura.proponer(filas, encabezado, SINONIMOS, (("fecha", lectura.es_fecha), ("importe", lectura.es_importe)))
    return encabezado, propuesta


def _signo(movimiento):
    return 1 if movimiento["sentido"] == MovimientoBancario.ABONO else -1


def orden_cronologico(movimientos):
    if not movimientos or any(m.get("saldo") is None for m in movimientos):
        return None
    for orden in (list(movimientos), list(reversed(movimientos))):
        if all(anterior["saldo"] + _signo(actual) * actual["importe"] == actual["saldo"] for anterior, actual in zip(orden, orden[1:])):
            return orden
    return None


def _cuadrar(movimientos):
    if any(m["saldo"] is None for m in movimientos):
        return False
    return True if orden_cronologico(movimientos) is not None else None


def movimientos_de_filas(filas, encabezado, columnas, cuenta, exigir_cuadre=True):
    columnas = {papel: int(indice) for papel, indice in columnas.items() if indice not in (None, "")}
    if "fecha" not in columnas:
        raise ErrorConciliacion("Indica qué columna es la fecha.")
    if not ({"abono", "cargo"} & set(columnas) or "importe" in columnas):
        raise ErrorConciliacion("Indica la columna de abonos y cargos, o la de importe con signo.")
    errores = []
    movimientos = []
    for numero, fila in enumerate(filas[encabezado + 1:], start=encabezado + 2):
        def valor(papel):
            indice = columnas.get(papel)
            return fila[indice] if indice is not None and indice < len(fila) else ""

        abono = lectura.importe(valor("abono")) if "abono" in columnas else None
        cargo = lectura.importe(valor("cargo")) if "cargo" in columnas else None
        con_signo = lectura.importe(valor("importe")) if "importe" in columnas else None
        if abono:
            sentido, monto = MovimientoBancario.ABONO, abs(abono)
        elif cargo:
            sentido, monto = MovimientoBancario.CARGO, abs(cargo)
        elif con_signo:
            sentido, monto = (MovimientoBancario.ABONO, con_signo) if con_signo > 0 else (MovimientoBancario.CARGO, -con_signo)
        else:
            if not any(c.strip() for c in fila):
                continue
            errores.append(f"Renglón {numero}: sin importe.")
            continue
        dia = lectura.fecha(valor("fecha"))
        if dia is None:
            errores.append(f"Renglón {numero}: fecha no reconocida ({_texto(valor('fecha'), 20)}).")
            continue
        saldo = lectura.importe(valor("saldo")) if "saldo" in columnas else None
        if "saldo" in columnas and saldo is None:
            errores.append(f"Renglón {numero}: saldo no reconocido.")
            continue
        movimientos.append(
            {
                "fecha": dia.isoformat(),
                "folio": "",
                "descripcion": _texto(valor("descripcion"), 300),
                "importe": monto,
                "saldo": saldo,
                "sentido": sentido,
                "clase": MovimientoBancario.ARCHIVO if sentido == MovimientoBancario.ABONO else MovimientoBancario.OTRO,
                "hora": "",
                "banco_origen": "",
                "cuenta_pagador": "",
                "nombre_pagador": "",
                "rastreo": "",
                "referencia": _texto(valor("referencia"), 40),
                "concepto": _texto(valor("concepto"), 200),
            }
        )
    if errores:
        raise ErrorConciliacion(" ".join(errores[:10]) + (f" (y {len(errores) - 10} más)" if len(errores) > 10 else ""))
    if not movimientos:
        raise ErrorConciliacion("El archivo no tiene movimientos.")
    if exigir_cuadre and "saldo" in columnas and _cuadrar(movimientos) is None:
        raise ErrorConciliacion("Los saldos del archivo no cuadran con los importes; revisa las columnas o el archivo.")

    def llave(m):
        return (m["fecha"], m["importe"], m["sentido"], m["referencia"], lectura.normal(m["descripcion"]))

    _ordinales(movimientos, llave)
    for m in movimientos:
        m["huella"] = "|".join([cuenta.identificador, m["fecha"], str(m["importe"]), m["sentido"], m["referencia"], lectura.normal(m["descripcion"])[:200], str(m.pop("ordinal"))])
    return movimientos


def recordar_columnas(cuenta, filas, encabezado, columnas):
    titulos = [lectura.normal(c) for c in filas[encabezado]]
    MapeoColumnas.objects.update_or_create(cuenta=cuenta, defaults={"mapeo": {"titulos": titulos, "columnas": columnas}})


def _titular(matricula):
    return Titular.objects.filter(matricula=matricula).exclude(estado=Titular.RECHAZADO).select_related("familia").first()


def saldos_en_orden(titular):
    miembros = libro.miembros_de(titular)
    pendientes = libro.pendientes_de(miembros)
    total = sum(p.saldo for p in pendientes)
    if total <= 0:
        return []
    partes, _ = reparto.repartir(total, pendientes, titular.pk, miembros, libro.orden_reparto())
    return [p.importe for p in partes]


def _regla(cuenta_pagador):
    return ReglaPagador.objects.filter(cuenta_pagador=cuenta_pagador, activa=True).select_related("titular").first()


def decidir(movimiento):
    negocio = Negocio.actual()

    def existe(matricula):
        return _titular(matricula) is not None

    def saldos_de(matricula):
        titular = _titular(matricula)
        return saldos_en_orden(titular) if titular else []

    def regla_de(cuenta):
        regla = _regla(cuenta)
        return regla.titular.matricula if regla is not None and regla.titular.estado != Titular.RECHAZADO else None

    def pagador_confiable(cuenta):
        regla = _regla(cuenta)
        return bool(parametro("aplicar_solo_por_pagador")) and regla is not None and regla.confirmaciones >= parametro("confirmaciones_pagador_confiable")

    return identificacion.decidir(
        movimiento["referencia"], movimiento["concepto"], movimiento["importe"], existe, saldos_de,
        cuenta_pagador=movimiento.get("cuenta_pagador", ""), regla_de=regla_de, pagador_confiable=pagador_confiable,
        longitud=negocio.longitud_matricula if negocio else 7,
    )


def _dia(valor):
    if valor is None or isinstance(valor, date):
        return valor
    return date.fromisoformat(valor)


def continuidad(cuenta, adaptador, resumen):
    if adaptador != Importacion.ESTADO_PDF:
        return Importacion.NO_VERIFICABLE
    resumen = resumen or {}
    inicio, fin = _dia(resumen.get("periodo_inicio")), _dia(resumen.get("periodo_fin"))
    if inicio is None or fin is None:
        return Importacion.CON_HUECO
    previas = Importacion.objects.filter(cuenta=cuenta, adaptador=Importacion.ESTADO_PDF, periodo_inicio__isnull=False, periodo_fin__isnull=False)
    if not previas.exists():
        return Importacion.PRIMERA
    mismo = previas.filter(periodo_inicio=inicio, periodo_fin=fin).order_by("creada", "id").first()
    if mismo is not None:
        if mismo.saldo_inicial != resumen.get("saldo_inicial") or mismo.saldo_final != resumen.get("saldo_final"):
            raise ErrorConciliacion(
                f"Ya se importó un estado del mismo periodo con otros saldos: aquel abrió en {formatear(mismo.saldo_inicial or 0)} y cerró en {formatear(mismo.saldo_final or 0)}; "
                f"este abre en {formatear(resumen.get('saldo_inicial') or 0)} y cierra en {formatear(resumen.get('saldo_final') or 0)}."
            )
        return mismo.continuidad
    if previas.filter(periodo_inicio__lte=fin, periodo_fin__gte=inicio).exists():
        return Importacion.CON_HUECO
    anterior = previas.filter(periodo_fin=inicio - timedelta(days=1)).order_by("-creada", "-id").first()
    if anterior is not None:
        if anterior.saldo_final != resumen.get("saldo_inicial"):
            raise ErrorConciliacion(
                f"No continúa el estado anterior: cerró el {anterior.periodo_fin:%d/%m/%Y} en {formatear(anterior.saldo_final or 0)} "
                f"y este abre en {formatear(resumen.get('saldo_inicial') or 0)}. No se importó nada."
            )
        return Importacion.VERIFICADA
    return Importacion.CON_HUECO


def pendientes_de_revision():
    aplicados = Q(lista__estado=MovimientoBancario.APLICADO, lista__confirmado_por__isnull=True)
    return (
        Importacion.objects.filter(continuidad__in=Importacion.A_REVISAR, revisada_por__isnull=True)
        .annotate(pagos=Count("lista", filter=aplicados), monto=Sum("lista__importe", filter=aplicados))
        .filter(pagos__gt=0)
        .select_related("cuenta__banco", "creada_por")
        .order_by("creada", "id")
    )


class RevisionPropia(ErrorConciliacion):
    pass


class ErrorLiberacion(ErrorConciliacion):
    pass


class ErrorParecido(ErrorConciliacion):
    pass


def retenidos(importacion):
    return importacion.lista.filter(estado=MovimientoBancario.POR_IDENTIFICAR, liberado_en__isnull=True).exclude(retencion="")


def con_retenidos():
    pendientes = Q(lista__estado=MovimientoBancario.POR_IDENTIFICAR, lista__liberado_en__isnull=True) & ~Q(lista__retencion="")
    return (
        Importacion.objects.annotate(retenidos=Count("lista", filter=pendientes), monto_retenido=Sum("lista__importe", filter=pendientes))
        .filter(retenidos__gt=0)
        .select_related("cuenta__banco")
        .order_by("creada", "id")
    )


def liberar(importacion, usuario, request=None, movimientos=None):
    if not usuario.tiene_permiso("conciliar_banco"):
        raise ErrorLiberacion("Solo quien concilia libera movimientos retenidos.")
    with transaction.atomic():
        consulta = retenidos(importacion)
        if movimientos is not None:
            consulta = consulta.filter(pk__in=[int(m) for m in movimientos])
        lista = list(consulta.order_by("id"))
        if not lista:
            raise ErrorLiberacion("No hay movimientos retenidos que liberar en esta importación.")
        aplicados = depositos = 0
        liberados = []
        cuenta = importacion.cuenta
        for movimiento in lista:
            hechos = MovimientoBancario.objects.filter(pk=movimiento.pk, liberado_en__isnull=True, estado=MovimientoBancario.POR_IDENTIFICAR).update(liberado_por=usuario, liberado_en=timezone.now())
            if hechos != 1:
                continue
            liberados.append({"movimiento": movimiento.pk, "importe": movimiento.importe, "motivos": movimiento.retencion})
            if movimiento.propuesta_id is not None or movimiento.posible_duplicado:
                continue
            datos = {
                "sentido": movimiento.sentido, "clase": movimiento.clase, "importe": movimiento.importe, "fecha": movimiento.fecha.isoformat(),
                "referencia": movimiento.referencia, "concepto": movimiento.concepto, "cuenta_pagador": movimiento.cuenta_pagador,
            }
            resultado, extra = destino(datos, cuenta)
            if resultado == "deposito":
                conciliar_deposito(movimiento, extra, usuario, request)
                depositos += 1
            elif resultado == identificacion.AUTOMATICA and aplicar_solo(movimiento, _titular(extra.matricula), extra, usuario, request):
                MovimientoBancario.objects.filter(pk=movimiento.pk).update(motivo="")
                aplicados += 1
        if not liberados:
            raise ErrorLiberacion("Los movimientos ya se habían liberado.")
        Importacion.objects.filter(pk=importacion.pk, liberada_por__isnull=True).update(liberada_por=usuario)
        if not retenidos(importacion).exists():
            Importacion.objects.filter(pk=importacion.pk, liberada_en__isnull=True).update(liberada_en=timezone.now())
        Importacion.objects.filter(pk=importacion.pk).update(aplicados=F("aplicados") + aplicados, depositos_emparejados=F("depositos_emparejados") + depositos)
        registrar(
            "importacion_liberada",
            usuario=usuario,
            objeto=importacion,
            datos={"archivo": importacion.nombre_archivo, "continuidad": importacion.continuidad, "aplicados": aplicados, "depositos": depositos, "liberados": liberados, "parcial": movimientos is not None},
            request=request,
        )
    return aplicados, depositos


def libero_algo(importacion, usuario):
    return importacion.liberada_por_id == usuario.pk or importacion.lista.filter(liberado_por=usuario).exists()


def marcar_revisada(importacion, usuario, request=None):
    if libero_algo(importacion, usuario):
        registrar("revision_propia_denegada", usuario=usuario, objeto=importacion, datos={"archivo": importacion.nombre_archivo, "motivo": "la_libero"}, request=request)
        raise RevisionPropia("Quien liberó movimientos de la importación no puede revisarla.")
    if importacion.creada_por_id == usuario.pk:
        registrar("revision_propia_denegada", usuario=usuario, objeto=importacion, datos={"archivo": importacion.nombre_archivo}, request=request)
        raise RevisionPropia("Quien importó no puede revisar su propia importación.")
    if not importacion.requiere_revision:
        raise ErrorConciliacion("Esta importación no necesita revisión.")
    with transaction.atomic():
        hechos = Importacion.objects.filter(pk=importacion.pk, revisada_por__isnull=True).update(revisada_por=usuario, revisada_en=timezone.now())
        if hechos != 1:
            raise ErrorConciliacion("Esta importación ya estaba revisada.")
        aplicados = importacion.lista.filter(estado=MovimientoBancario.APLICADO).aggregate(n=Count("id"), t=Sum("importe"))
        registrar(
            "importacion_revisada",
            usuario=usuario,
            objeto=importacion,
            datos={"archivo": importacion.nombre_archivo, "continuidad": importacion.continuidad, "importo": str(importacion.importo), "pagos": aplicados["n"], "monto": aplicados["t"] or 0},
            request=request,
        )


def sin_respaldo_vigentes():
    return MovimientoBancario.objects.filter(sin_respaldo=True, estado=MovimientoBancario.APLICADO).select_related("pago__titular", "pago__recibo", "cuenta__banco").order_by("fecha", "id")


def _aplicados_editables():
    return MovimientoBancario.objects.filter(estado=MovimientoBancario.APLICADO, importacion__adaptador=Importacion.ARCHIVO, confirmado_por__isnull=True)


def expuesto():
    return _aplicados_editables().aggregate(t=Sum("importe"))["t"] or 0


DIAS_SEMANA = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
ACUMULADO = "acumulado"
CLAVES_TOPES = DIAS_SEMANA + (ACUMULADO,)
NOMBRES_TOPES = dict(zip(CLAVES_TOPES, ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo", "Tope acumulado")))


def topes_diarios():
    guardados = dict(TopeDiarioBanco.objects.values_list("dia", "importe"))
    return [int(guardados.get(dia, 0) or 0) for dia in range(7)]


def tope_del_dia(dia):
    return topes_diarios()[dia.weekday()]


def topes_actuales():
    valores = dict(zip(DIAS_SEMANA, topes_diarios()))
    valores[ACUMULADO] = int(parametro("tope_aplicado_sin_respaldo"))
    return valores


def guardar_topes(nuevos, usuario=None, request=None, origen=""):
    from configuracion.models import Parametro

    limpios = {}
    for clave in CLAVES_TOPES:
        valor = int(nuevos.get(clave) or 0)
        if valor < 0:
            raise ErrorConciliacion("Los topes no pueden ser negativos.")
        limpios[clave] = valor
    with transaction.atomic():
        antes = topes_actuales()
        for dia, clave in enumerate(DIAS_SEMANA):
            TopeDiarioBanco.objects.update_or_create(dia=dia, defaults={"importe": limpios[clave]})
        Parametro.objects.update_or_create(clave="tope_aplicado_sin_respaldo", defaults={"valor": str(limpios[ACUMULADO])})
        despues = topes_actuales()
        if antes == despues:
            return False
        datos = {"antes": antes, "despues": despues, "cambios": {c: [antes[c], despues[c]] for c in CLAVES_TOPES if antes[c] != despues[c]}}
        if origen:
            datos["origen"] = origen
        registrar("topes_banco_cambiados", usuario=usuario, datos=datos, request=request)
    return True


def aplicado_solo_en(dia):
    return MovimientoBancario.objects.filter(dia_aplicado_solo=dia).aggregate(t=Sum("importe"))["t"] or 0


def cabe_en_tope_del_dia(importe, usado, tope):
    return importe > 0 and usado + importe <= tope


def uso_de_topes(hoy=None):
    hoy = hoy or hoy_negocio()
    return {
        "dia": hoy,
        "nombre_dia": DIAS_SEMANA[hoy.weekday()],
        "aplicado_hoy": aplicado_solo_en(hoy),
        "tope_hoy": tope_del_dia(hoy),
        "acumulado": expuesto(),
        "tope_acumulado": int(parametro("tope_aplicado_sin_respaldo")),
    }


def cambios_de_topes_ajenos(usuario, dias=7):
    from auditoria.models import Evento

    desde = timezone.now() - timedelta(days=dias)
    eventos = Evento.objects.filter(accion="topes_banco_cambiados", momento__gte=desde).exclude(usuario=usuario).select_related("usuario").order_by("-numero")[:50]
    lista = []
    for evento in eventos:
        cambios = (evento.datos or {}).get("cambios") or {}
        renglones = []
        for clave in CLAVES_TOPES:
            par = cambios.get(clave)
            if isinstance(par, list) and len(par) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in par):
                renglones.append({"clave": clave, "nombre": NOMBRES_TOPES[clave], "antes": par[0], "despues": par[1]})
        lista.append({"momento": evento.momento, "quien": str(evento.usuario) if evento.usuario else "Asistente de instalación", "cambios": renglones})
    return lista


def antiguos_sin_respaldo(hoy=None):
    hoy = hoy or hoy_negocio()
    limite = hoy - timedelta(days=max(int(parametro("dias_sin_respaldo_alerta")), 1))
    return _aplicados_editables().filter(sin_respaldo=False, fecha__lt=limite).select_related("pago__titular", "pago__recibo", "cuenta__banco").order_by("fecha", "id")


def marcar_sin_respaldo(importacion, request=None):
    if importacion.adaptador != Importacion.ESTADO_PDF or importacion.periodo_inicio is None or importacion.periodo_fin is None:
        return 0
    candidatos = _aplicados_editables().filter(cuenta=importacion.cuenta, sin_respaldo=False, fecha__gte=importacion.periodo_inicio, fecha__lte=importacion.periodo_fin).select_related("pago__recibo")
    marcados = 0
    for movimiento in candidatos:
        hechos = MovimientoBancario.objects.filter(pk=movimiento.pk, sin_respaldo=False, confirmado_por__isnull=True).update(sin_respaldo=True, sin_respaldo_en=timezone.now())
        if hechos != 1:
            continue
        marcados += 1
        registrar(
            "pago_sin_respaldo",
            objeto=movimiento,
            titular=movimiento.pago.titular_id,
            datos={"importe": movimiento.importe, "fecha": movimiento.fecha, "recibo": str(movimiento.pago.recibo), "estado_oficial": importacion.nombre_archivo, "importacion_editable": movimiento.importacion_id},
            request=request,
        )
    return marcados


def texto_parecido(otro):
    via = "con comprobante" if otro.importacion.origen == Importacion.AVISO else "en el estado de cuenta"
    recibo = f" (recibo {otro.pago.recibo})" if otro.pago_id else ""
    return f"Puede ser la misma transferencia que ya se registró {via}{recibo}. Si es la misma, márcala como el mismo movimiento; si es otro pago, aplícala."


def puede_aplicarse_solo(movimiento, titular, candidatos=None, via=None):
    return parecido(movimiento, titular, candidatos, via) is None


def _detener_por_parecido(movimiento, otro, decision):
    from transferencias import servicios as transferencias

    motivo = texto_parecido(otro)
    MovimientoBancario.objects.filter(pk=movimiento.pk).update(
        sugerencia=decision.matricula, alternativas=list(decision.alternativas), coincide_importe=decision.coincide_importe, parecido_a=otro, motivo=motivo
    )
    transferencias.detenido_por_parecido(movimiento, motivo)


def aplicar_solo(movimiento, titular, decision, usuario, request=None, candidatos=None):
    otro = parecido(movimiento, titular, candidatos)
    if otro is not None:
        _detener_por_parecido(movimiento, otro, decision)
        return False
    aplicar(movimiento, titular, usuario, request)
    return True


def _completar_con(existente, nuevo):
    if nuevo.importacion.adaptador != Importacion.ESTADO_PDF:
        return
    cambios = {campo: getattr(nuevo, campo) for campo in MovimientoBancario.COMPLETABLES if getattr(nuevo, campo) and not getattr(existente, campo)}
    MovimientoBancario.objects.filter(pk=existente.pk, confirmado_por__isnull=True).update(confirmado_por=nuevo, **cambios)


def ligar_otra_via(existente, datos, cuenta, importacion, adaptador):
    nuevo = MovimientoBancario.objects.create(
        cuenta=cuenta, importacion=importacion, estado=MovimientoBancario.MISMO, mismo_que=existente,
        **{k: v for k, v in datos.items() if k not in ("fecha",)}, fecha=datetime.fromisoformat(datos["fecha"]).date(),
    )
    _completar_con(existente, nuevo)
    registrar("movimiento_otra_via", objeto=nuevo, datos={"mismo_que": existente.pk, "importe": nuevo.importe, "confirma_estado_oficial": adaptador == Importacion.ESTADO_PDF})
    return nuevo


def _grupo_vivo(raiz):
    return raiz.estado in (MovimientoBancario.APLICADO, MovimientoBancario.POR_IDENTIFICAR)


def _quienes(movimiento, grupo):
    senalada, _ = de_quien(movimiento, Titular)
    return senalada, (grupo.titulares[0] if grupo.titulares else None)


def _de_familias_distintas(senalada, del_otro, grupo):
    return senalada is not None and del_otro is not None and not grupo.de_la_raiz(senalada)


def aviso_de_identidades(movimiento):
    if movimiento.parecido_a_id is None:
        return ""
    otro = movimiento.parecido_a
    raiz = otro.mismo_que or otro
    grupo = grupos.grupo_de(raiz)
    senalada, del_otro = _quienes(movimiento, grupo)
    if not _de_familias_distintas(senalada, del_otro, grupo):
        return ""
    estado = "aplicado a" if raiz.estado == MovimientoBancario.APLICADO else "propuesto para"
    return f"Este movimiento señala a {senalada.nombre_completo}; el otro está {estado} {del_otro.nombre_completo}."


def ligar_a_mano(movimiento, usuario, request=None):
    from transferencias import servicios as transferencias

    with transaction.atomic():
        fresco = MovimientoBancario.objects.select_related("importacion").get(pk=movimiento.pk)
        if fresco.estado != MovimientoBancario.POR_IDENTIFICAR:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        if fresco.parecido_a_id is None:
            raise ErrorConciliacion("Este movimiento no tiene otro movimiento con el que se parezca.")
        otro = MovimientoBancario.objects.select_related("mismo_que").get(pk=fresco.parecido_a_id)
        raiz = otro.mismo_que or otro
        if not _grupo_vivo(raiz):
            raise ErrorConciliacion("El otro movimiento ya no está vigente (se descartó o se canceló su pago).")
        if raiz.pk == fresco.pk:
            raise ErrorConciliacion("El movimiento ya está en el mismo grupo.")
        suyo, del_otro = grupos.grupo_de(fresco), grupos.grupo_de(raiz)
        senalada, de_la_raiz = _quienes(fresco, del_otro)
        if suyo.vias & del_otro.vias:
            raise ErrorConciliacion("El otro movimiento ya tiene uno de esa misma vía: no puede ser la misma transferencia.")
        hechos = MovimientoBancario.objects.filter(pk=fresco.pk, estado=MovimientoBancario.POR_IDENTIFICAR).update(
            estado=MovimientoBancario.MISMO, mismo_que=raiz, parecido_a=None, resuelto_por=usuario, resuelto_en=timezone.now()
        )
        if hechos != 1:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        MovimientoBancario.objects.filter(mismo_que=fresco).update(mismo_que=raiz)
        MovimientoBancario.objects.filter(pk=fresco.pk, confirmado_por__isnull=False).update(confirmado_por=None)
        for propio in suyo.todos:
            _completar_con(raiz, propio)
        transferencias.ligado_en_conciliacion(fresco, raiz, usuario)
        registrar(
            "movimiento_ligado_a_mano", usuario=usuario, objeto=fresco, request=request,
            datos={"mismo_que": raiz.pk, "importe": fresco.importe, "senala_a": senalada.matricula if senalada else "", "otro_de": de_la_raiz.matricula if de_la_raiz else ""},
        )


def candidatos_deposito(cuenta, importe, dia):
    tolerancia = timedelta(days=parametro("dias_tolerancia_deposito"))
    return Traslado.objects.filter(
        tipo=Traslado.DEPOSITO, estado=Traslado.POR_CONCILIAR, cuenta_bancaria=cuenta, importe=importe,
        fecha_deposito__gte=dia - tolerancia, fecha_deposito__lte=dia + tolerancia, movimiento__isnull=True,
    ).select_related("origen")


def destino(movimiento, cuenta):
    if movimiento["sentido"] != MovimientoBancario.ABONO:
        return "informativo", None
    if movimiento["clase"] == MovimientoBancario.EFECTIVO:
        candidatos = list(candidatos_deposito(cuenta, movimiento["importe"], datetime.fromisoformat(movimiento["fecha"]).date()))
        return ("deposito", candidatos[0]) if len(candidatos) == 1 else ("sin_pista", None)
    if movimiento["clase"] in COBRABLES:
        decision = decidir(movimiento)
        return decision.resultado, decision
    return "informativo", None


def _titular_decidido(resultado, decision):
    if resultado in (identificacion.AUTOMATICA, identificacion.SUGERIDA) and decision.matricula:
        return _titular(decision.matricula)
    return None


def _avisar_parecido(movimiento, via, titular, candidatos):
    otro = parecido(movimiento, titular, candidatos) if titular is not None else parecido_sin_titular(movimiento, via, candidatos)
    if otro is not None:
        MovimientoBancario.objects.filter(pk=movimiento.pk).update(parecido_a=otro, motivo=texto_parecido(otro))


def _provisional(cuenta, datos):
    return MovimientoBancario(
        cuenta=cuenta, fecha=date.fromisoformat(datos["fecha"]), sentido=datos["sentido"], importe=datos["importe"],
        rastreo=datos.get("rastreo", ""), cuenta_pagador=datos.get("cuenta_pagador", ""),
    )


def vista_previa(cuenta, movimientos, adaptador=None):
    cuentas = Counter()
    existentes = set(MovimientoBancario.objects.filter(huella__in=[m["huella"] for m in movimientos]).values_list("huella", flat=True))
    iguales = Counter(llave_de_texto(m) for m in movimientos)
    candidatos = cargar(cuenta.pk, movimientos)
    for movimiento in movimientos:
        if movimiento["huella"] in existentes:
            cuentas["duplicado"] += 1
            continue
        resultado, decision = destino(movimiento, cuenta)
        if adaptador:
            titular = _titular_decidido(resultado, decision)
            grupo, dudoso, _ = buscar_el_mismo(candidatos, movimiento, via_de(Importacion.MANUAL, adaptador), None, titular, iguales[llave_de_texto(movimiento)])
            if grupo is not None or dudoso:
                cuentas["otra_via" if grupo is not None else "posibles_duplicados"] += 1
                continue
        if resultado == identificacion.AUTOMATICA and not puede_aplicarse_solo(_provisional(cuenta, movimiento), _titular(decision.matricula), candidatos, via_de(Importacion.MANUAL, adaptador)):
            resultado = identificacion.SUGERIDA
        cuentas[resultado] += 1
    return {
        "total": len(movimientos),
        "duplicados": cuentas["duplicado"],
        "automaticos": cuentas[identificacion.AUTOMATICA],
        "sugeridos": cuentas[identificacion.SUGERIDA],
        "sin_pista": cuentas[identificacion.SIN_PISTA],
        "depositos": cuentas["deposito"],
        "informativos": cuentas["informativo"],
        "otra_via": cuentas["otra_via"],
        "posibles_duplicados": cuentas["posibles_duplicados"],
        "abonos": sum(m["importe"] for m in movimientos if m["sentido"] == MovimientoBancario.ABONO),
        "cargos": sum(m["importe"] for m in movimientos if m["sentido"] == MovimientoBancario.CARGO),
    }


def momento(dia, hora=""):
    negocio = Negocio.actual()
    zona = ZoneInfo(negocio.zona_horaria) if negocio else timezone.get_default_timezone()
    try:
        reloj = time.fromisoformat(hora) if hora else time(12, 0)
    except ValueError:
        reloj = time(12, 0)
    return datetime.combine(dia, reloj, tzinfo=zona)


def aplicar(movimiento, titular, usuario, request=None):
    with transaction.atomic():
        fresco = MovimientoBancario.objects.get(pk=movimiento.pk)
        if fresco.pago_id is not None or fresco.estado not in (MovimientoBancario.POR_IDENTIFICAR,):
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        if titular.estado == Titular.RECHAZADO:
            raise ErrorConciliacion("No se aplica a un registro rechazado.")
        pago = libro.registrar_pago(
            titular, fresco.importe, Pago.BANCO, usuario, request=request, serie=parametro("serie_recibos_banco"),
            fecha=momento(fresco.fecha, fresco.hora), movimiento=fresco,
        )
        hechos = MovimientoBancario.objects.filter(pk=fresco.pk, pago__isnull=True).update(estado=MovimientoBancario.APLICADO, pago=pago, resuelto_por=usuario, resuelto_en=timezone.now())
        if hechos != 1:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        from . import llegadas
        from transferencias import servicios as transferencias

        llegadas.transferencia_aplicada(pago)
        transferencias.resuelto_en_conciliacion(fresco, usuario, titular=titular)
        if fresco.retencion and fresco.liberado_en is None and usuario is not None:
            MovimientoBancario.objects.filter(pk=fresco.pk, liberado_en__isnull=True).update(liberado_por=usuario, liberado_en=timezone.now())
    return pago


def aprender(cuenta_pagador, titular):
    if not cuenta_pagador:
        return None
    regla = ReglaPagador.objects.filter(cuenta_pagador=cuenta_pagador).first()
    ahora = timezone.now()
    if regla is None:
        return ReglaPagador.objects.create(cuenta_pagador=cuenta_pagador, titular=titular, familia_id=titular.familia_id, confirmaciones=1, ultima_vez=ahora)
    if regla.titular_id == titular.pk:
        regla.confirmaciones += 1
    else:
        regla.titular = titular
        regla.confirmaciones = 1
    regla.familia_id = titular.familia_id
    regla.ultima_vez = ahora
    regla.activa = True
    regla.save()
    return regla


def conciliar_deposito(movimiento, traslado, usuario, request=None):
    with transaction.atomic():
        fresco = MovimientoBancario.objects.get(pk=movimiento.pk)
        if fresco.estado != MovimientoBancario.POR_IDENTIFICAR:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        if fresco.clase != MovimientoBancario.EFECTIVO:
            raise ErrorConciliacion("Solo un depósito en efectivo se empareja con un depósito de caja.")
        if not candidatos_deposito(fresco.cuenta, fresco.importe, fresco.fecha).filter(pk=traslado.pk).exists():
            raise ErrorConciliacion("Ese depósito de caja no corresponde por cuenta, importe o fecha, o ya está conciliado.")
        cambiados = Traslado.objects.filter(pk=traslado.pk, estado=Traslado.POR_CONCILIAR).update(estado=Traslado.CONCILIADO, resuelto_en=timezone.now())
        if cambiados != 1:
            raise ErrorConciliacion("Ese depósito de caja ya está conciliado.")
        MovimientoBancario.objects.filter(pk=fresco.pk).update(estado=MovimientoBancario.CONCILIADO, traslado=traslado, resuelto_por=usuario, resuelto_en=timezone.now())
        registrar("deposito_conciliado", usuario=usuario, objeto=traslado, datos={"movimiento": fresco.pk, "importe": fresco.importe, "registro": str(traslado.origen)}, request=request)


def senales_de_saldo(cuenta, importacion, movimientos):
    if not movimientos or any(m.get("saldo") is None for m in movimientos):
        return []
    orden = orden_cronologico(movimientos)
    if orden is None:
        return ["saldos_no_cuadran"]
    apertura = orden[0]["saldo"] - _signo(orden[0]) * orden[0]["importe"]
    cadena = {apertura} | {m["saldo"] for m in orden}
    conocido = (
        MovimientoBancario.objects.filter(cuenta=cuenta, saldo__isnull=False)
        .exclude(importacion=importacion)
        .exclude(retencion__contains="saldos_no_cuadran")
        .exclude(retencion__contains="saldo_no_continua")
        .order_by("-fecha", "-id")
        .first()
    )
    if conocido is None or conocido.saldo not in cadena:
        return ["saldo_no_continua"]
    return []


def senales_de_movimiento(movimiento, titular, repetida, hoy, retener_excedente=True):
    motivos = []
    if titular.estado != Titular.ACTIVO:
        motivos.append("titular_inactivo")
    tope = int(parametro("tope_pago_carpeta"))
    if tope and movimiento.importe > tope:
        motivos.append("tope_pago")
    if movimiento.fecha > hoy:
        motivos.append("fecha_futura")
    elif Importacion.objects.filter(cuenta=movimiento.cuenta, adaptador=Importacion.ESTADO_PDF, periodo_inicio__lte=movimiento.fecha, periodo_fin__gte=movimiento.fecha).exists():
        motivos.append("fuera_de_estado")
    if repetida:
        motivos.append("matricula_repetida")
    if retener_excedente and movimiento.importe > sum(p.saldo for p in libro.pendientes_de(libro.miembros_de(titular))):
        motivos.append("excede_adeudo")
    return motivos


def _retener(movimiento, motivos, resultado, extra):
    cambios = {"retencion": ",".join(dict.fromkeys(motivos))[:200]}
    if resultado == identificacion.AUTOMATICA:
        cambios.update(sugerencia=extra.matricula, alternativas=list(extra.alternativas), motivo="retenido_sin_revision", coincide_importe=extra.coincide_importe)
    MovimientoBancario.objects.filter(pk=movimiento.pk).update(**cambios)


def importar(cuenta, movimientos, adaptador, nombre, sha256, usuario, resumen=None, request=None, origen=Importacion.MANUAL, retener_excedente=True, sin_aplicar=False):
    resumen = resumen or {}
    if origen == Importacion.MANUAL and usuario is None:
        raise ErrorConciliacion("Una importación manual necesita a la persona que la hace.")
    with transaction.atomic():
        clasificacion = continuidad(cuenta, adaptador, resumen)
        vigilado = origen in (Importacion.CARPETA, Importacion.AVISO) and adaptador == Importacion.ARCHIVO
        pdf_sin_cadena = origen == Importacion.CARPETA and adaptador == Importacion.ESTADO_PDF and clasificacion != Importacion.VERIFICADA
        importacion = Importacion.objects.create(
            continuidad=clasificacion, origen=origen, retenida=pdf_sin_cadena,
            cuenta=cuenta, nombre_archivo=lectura.nombre_saneado(nombre), sha256=sha256, adaptador=adaptador,
            periodo_inicio=resumen.get("periodo_inicio") or min(m["fecha"] for m in movimientos),
            periodo_fin=resumen.get("periodo_fin") or max(m["fecha"] for m in movimientos),
            saldo_inicial=resumen.get("saldo_inicial"), saldo_final=resumen.get("saldo_final"),
            depositos=sum(m["importe"] for m in movimientos if m["sentido"] == MovimientoBancario.ABONO),
            retiros=sum(m["importe"] for m in movimientos if m["sentido"] == MovimientoBancario.CARGO),
            movimientos=len(movimientos), creada_por=usuario,
        )
        cuentas = Counter()
        candidatos = []
        via = via_de(origen, adaptador)
        iguales = Counter(llave_de_texto(m) for m in movimientos)
        candidatos_del_archivo = cargar(cuenta.pk, movimientos)
        for datos in movimientos:
            if MovimientoBancario.objects.filter(huella=datos["huella"]).exists():
                cuentas["duplicados"] += 1
                continue
            resultado, extra = destino(datos, cuenta)
            titular = _titular_decidido(resultado, extra)
            grupo, dudoso, parecido_a = buscar_el_mismo(candidatos_del_archivo, datos, via, importacion.pk, titular, iguales[llave_de_texto(datos)])
            if grupo is not None:
                candidatos_del_archivo.agregar(grupo, ligar_otra_via(grupo.raiz, datos, cuenta, importacion, adaptador))
                cuentas["otra_via"] += 1
                continue
            if dudoso:
                MovimientoBancario.objects.create(
                    cuenta=cuenta, importacion=importacion, estado=MovimientoBancario.POR_IDENTIFICAR, posible_duplicado=True,
                    parecido_a=parecido_a, motivo=texto_parecido(parecido_a) if parecido_a else "",
                    **{k: v for k, v in datos.items() if k not in ("fecha",)}, fecha=datetime.fromisoformat(datos["fecha"]).date(),
                )
                cuentas["nuevos"] += 1
                cuentas["posibles_duplicados"] += 1
                continue
            if sin_aplicar and resultado == "deposito":
                resultado, extra = identificacion.SIN_PISTA, None
            elif sin_aplicar and resultado == identificacion.AUTOMATICA:
                resultado = identificacion.SUGERIDA
            estado = MovimientoBancario.INFORMATIVO if resultado == "informativo" else MovimientoBancario.POR_IDENTIFICAR
            movimiento = MovimientoBancario.objects.create(
                cuenta=cuenta, importacion=importacion, estado=estado,
                **{k: v for k, v in datos.items() if k not in ("fecha",)}, fecha=datetime.fromisoformat(datos["fecha"]).date(),
            )
            cuentas["nuevos"] += 1
            if resultado in ("deposito", identificacion.AUTOMATICA):
                candidatos.append((movimiento, resultado, extra))
            elif resultado in (identificacion.SUGERIDA, identificacion.SIN_PISTA):
                if extra is not None:
                    MovimientoBancario.objects.filter(pk=movimiento.pk).update(
                        sugerencia=extra.matricula, alternativas=list(extra.alternativas), motivo=extra.motivo, coincide_importe=extra.coincide_importe
                    )
                cuentas["sugeridos" if resultado == identificacion.SUGERIDA else "sin_pista"] += 1
                _avisar_parecido(movimiento, via, titular, candidatos_del_archivo)
        del_archivo = []
        if pdf_sin_cadena:
            del_archivo = ["sin_continuidad"]
        elif vigilado:
            del_archivo = senales_de_saldo(cuenta, importacion, movimientos)
            por_aplicar = sum(m.importe for m, resultado, _ in candidatos if resultado == identificacion.AUTOMATICA)
            if por_aplicar and expuesto() + por_aplicar > int(parametro("tope_aplicado_sin_respaldo")):
                del_archivo.append("tope_exposicion")
        if del_archivo and candidatos:
            Importacion.objects.filter(pk=importacion.pk).update(retenida=True)
        hoy = hoy_negocio()
        vistas = Counter()
        tope_hoy = tope_del_dia(hoy) if vigilado else 0
        usado_hoy = aplicado_solo_en(hoy) if vigilado else 0
        for movimiento, resultado, extra in candidatos:
            if del_archivo:
                _retener(movimiento, del_archivo, resultado, extra)
                cuentas["retenidos"] += 1
                continue
            if resultado == "deposito":
                conciliar_deposito(movimiento, extra, usuario, request)
                cuentas["depositos"] += 1
                continue
            titular = _titular(extra.matricula)
            if vigilado:
                vistas[titular.pk] += 1
                motivos = senales_de_movimiento(movimiento, titular, vistas[titular.pk] > 1, hoy, retener_excedente)
                if motivos:
                    _retener(movimiento, motivos, resultado, extra)
                    cuentas["retenidos"] += 1
                    continue
                if not cabe_en_tope_del_dia(movimiento.importe, usado_hoy, tope_hoy):
                    _retener(movimiento, ["tope_dia"], resultado, extra)
                    cuentas["retenidos"] += 1
                    cuentas["tope_dia"] += 1
                    continue
            if not aplicar_solo(movimiento, titular, extra, usuario, request, candidatos_del_archivo):
                cuentas["sugeridos"] += 1
                continue
            if vigilado:
                MovimientoBancario.objects.filter(pk=movimiento.pk, dia_aplicado_solo__isnull=True).update(dia_aplicado_solo=hoy)
                usado_hoy += movimiento.importe
            cuentas["aplicados"] += 1
        Importacion.objects.filter(pk=importacion.pk).update(
            nuevos=cuentas["nuevos"], duplicados=cuentas["duplicados"], aplicados=cuentas["aplicados"], otra_via=cuentas["otra_via"],
            sugeridos=cuentas["sugeridos"], sin_pista=cuentas["sin_pista"], depositos_emparejados=cuentas["depositos"],
        )
        importacion.refresh_from_db()
        registrar(
            "importacion_bancaria",
            usuario=usuario,
            objeto=importacion,
            datos={
                "archivo": importacion.nombre_archivo, "sha256": sha256, "cuenta": str(cuenta), "adaptador": adaptador, "continuidad": clasificacion, "origen": origen, "retenida": importacion.retenida,
                "periodo": [str(importacion.periodo_inicio), str(importacion.periodo_fin)], "saldo_inicial": importacion.saldo_inicial, "saldo_final": importacion.saldo_final,
                "total_abonos": importacion.depositos, "total_cargos": importacion.retiros, "movimientos": len(movimientos),
                "aplicados_monto": importacion.lista.filter(estado=MovimientoBancario.APLICADO).aggregate(t=Sum("importe"))["t"] or 0,
                "senales_archivo": del_archivo, **dict(cuentas),
            },
            request=request,
        )
        marcar_sin_respaldo(importacion, request)
    return importacion


def _exigir_otro_pago(movimiento, titular, accion, es_otro_pago, usuario, request):
    otro = parecido(movimiento, titular)
    if otro is None:
        return
    if not es_otro_pago:
        raise ErrorParecido(texto_parecido(otro))
    registrar(
        "movimiento_es_otro_pago", usuario=usuario, objeto=movimiento, titular=titular.pk,
        datos={"accion": accion, "parecido_a": otro.pk, "importe": movimiento.importe, "matricula": titular.matricula}, request=request,
    )


def confirmar(movimiento, titular, usuario, request=None, es_otro_pago=False):
    with transaction.atomic():
        _exigir_otro_pago(movimiento, titular, "confirmar", es_otro_pago, usuario, request)
        pago = aplicar(movimiento, titular, usuario, request)
        regla = aprender(movimiento.cuenta_pagador, titular)
        registrar(
            "movimiento_confirmado",
            usuario=usuario,
            objeto=movimiento,
            titular=titular.pk,
            datos={"importe": movimiento.importe, "importe_texto": formatear(movimiento.importe), "sugerencia": movimiento.sugerencia, "confirmado_a": titular.matricula, "regla": regla.confirmaciones if regla else None},
            request=request,
        )
    return pago


def proponer(movimiento, titular, usuario, request=None, es_otro_pago=False):
    with transaction.atomic():
        _exigir_otro_pago(movimiento, titular, "proponer", es_otro_pago, usuario, request)
        hechos = MovimientoBancario.objects.filter(pk=movimiento.pk, estado=MovimientoBancario.POR_IDENTIFICAR).update(propuesta=titular, propuesta_por=usuario, propuesta_en=timezone.now())
        if hechos != 1:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        registrar("movimiento_propuesto", usuario=usuario, objeto=movimiento, titular=titular.pk, datos={"matricula": titular.matricula, "importe": movimiento.importe}, request=request)


def no_es_cobro(movimiento, motivo, usuario, request=None):
    from transferencias import servicios as transferencias

    motivo = " ".join(str(motivo or "").split())[:300]
    if not motivo:
        raise ErrorConciliacion("Escribe el motivo.")
    with transaction.atomic():
        hechos = MovimientoBancario.objects.filter(pk=movimiento.pk, estado=MovimientoBancario.POR_IDENTIFICAR).update(estado=MovimientoBancario.NO_COBRO, nota=motivo, resuelto_por=usuario, resuelto_en=timezone.now())
        if hechos != 1:
            raise ErrorConciliacion("El movimiento ya está resuelto.")
        transferencias.resuelto_en_conciliacion(movimiento, usuario, nota=motivo)
        registrar("movimiento_no_cobro", usuario=usuario, objeto=movimiento, datos={"importe": movimiento.importe, "motivo": motivo}, request=request)


SEGURO = "seguro"
REVISAR = "revisar"
SIN_PISTA = "sin_pista"


def de_quien(movimiento, modelo_titular):
    if movimiento.propuesta_id:
        return movimiento.propuesta, SEGURO
    if not movimiento.sugerencia:
        return None, SIN_PISTA
    titular = modelo_titular.objects.filter(matricula=movimiento.sugerencia).exclude(estado=modelo_titular.RECHAZADO).first()
    if titular is None:
        return None, SIN_PISTA
    claro = movimiento.coincide_importe and not movimiento.alternativas and not movimiento.posible_duplicado and not movimiento.retencion and not movimiento.parecido_a_id
    return titular, SEGURO if claro else REVISAR
