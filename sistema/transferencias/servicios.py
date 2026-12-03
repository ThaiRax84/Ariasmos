import logging
import re
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from auditoria.servicios import registrar as bitacora
from banco import conciliacion, llegadas
from banco.models import CuentaBancaria, MovimientoBancario, ReglaPagador
from cobros import libro
from configuracion.models import Negocio, con_vocabulario, parametro, vocabulario, zona_negocio
from titulares.models import Titular

from . import agenda, cep, comprobante, emparejar, instituciones, seguridad
from .models import APLICADO, DEVUELTO, ESPERANDO, FALTA_DATO, POR_REVISAR, RECHAZADO, YA_REGISTRADO, Comprobante

logger = logging.getLogger(__name__)

REINTENTOS_DE_FABRICA = (5, 30, 120)
ORIGEN = llegadas.Origen("comprobante", "Transferencia comprobada", retener_excedente=False)
ESTADO_DE = {
    seguridad.YA_REGISTRADO: YA_REGISTRADO,
    seguridad.POR_REVISAR: POR_REVISAR,
    seguridad.REVISAR_DATOS: FALTA_DATO,
    seguridad.RECHAZAR: RECHAZADO,
    seguridad.DESCARTAR: DEVUELTO,
}
FALLO_AL_COMPROBAR = "No se pudo comprobar por un fallo del sistema."
DESCARTADO = 'Ese movimiento se marcó como "no es cobro" en Conciliación.'
SIN_CUENTA = "Primero registra la CLABE de tu cuenta en Datos de pago."
CUENTA_INCIERTA = "El pago está comprobado, pero no se pudo saber con certeza a qué cuenta del negocio llegó. Revísalo en Cobrar · Transferencias."


def reintentos_validos(texto):
    try:
        minutos = tuple(int(valor) for valor in str(texto).split(","))
    except ValueError:
        return None
    if not 1 <= len(minutos) <= 3 or any(not 1 <= m <= 1440 for m in minutos) or list(minutos) != sorted(set(minutos)):
        return None
    return minutos


def plan():
    minutos = reintentos_validos(parametro("transferencias_reintentos")) or REINTENTOS_DE_FABRICA
    return tuple(timedelta(minutes=m) for m in minutos)


def _lectura(datos):
    respuestas = {"clave_rastreo": seguridad.normalizar_clave(datos.get("clave_rastreo"))}
    if datos.get("monto"):
        respuestas["monto"] = cep.monto_texto(datos["monto"])
    if datos.get("fecha"):
        respuestas["fecha"] = datos["fecha"].isoformat()
    banco = instituciones.por_clave(datos.get("emisor"))
    if banco is not None:
        respuestas["banco_emisor"] = banco.nombre
    return comprobante.completar(comprobante.Lectura(), respuestas)


def _clave_usada(clave, comprobante_propio):
    return Comprobante.objects.filter(clave_rastreo=clave).exclude(pk=comprobante_propio.pk).exists()


def _duplicado(origen, lectura, usuario, contacto, ahora):
    paso = seguridad.antes_de_consultar(lectura.clave_rastreo, lambda clave: True)
    return Comprobante.objects.create(
        origen=origen, estado=YA_REGISTRADO, motivo=paso.motivo[:200], fecha=lectura.fecha, monto_centavos=lectura.monto,
        emisor=lectura.banco_emisor, aviso_en=ahora, creado_por=usuario, contacto=contacto,
    )


def _nuevo(origen, lectura, usuario, contacto, ahora):
    estado = FALTA_DATO if lectura.faltan else ESPERANDO
    return Comprobante(
        origen=origen, estado=estado, motivo=" ".join(lectura.preguntas)[:200], clave_rastreo=lectura.clave_rastreo, fecha=lectura.fecha,
        monto_centavos=lectura.monto, emisor=lectura.banco_emisor, aviso_en=ahora, creado_por=usuario, contacto=contacto,
        proxima_consulta=None if lectura.faltan else ahora,
    )


def _completar(existente, lectura, ahora):
    existente.estado = FALTA_DATO if lectura.faltan else ESPERANDO
    existente.proxima_consulta = None if lectura.faltan else ahora
    existente.motivo = " ".join(lectura.preguntas)[:200]
    existente.fecha, existente.monto_centavos, existente.emisor, existente.aviso_en = lectura.fecha, lectura.monto, lectura.banco_emisor, ahora
    return existente


def _sin_comprobar(c):
    return c.estado == ESPERANDO and c.intentos == 0


def _fallo(c):
    return c.estado in (ESPERANDO, POR_REVISAR) and c.motivo.startswith(FALLO_AL_COMPROBAR)


def _repetida(c):
    return c.estado != FALTA_DATO and not _sin_comprobar(c) and not _fallo(c)


def _por_comprobar(c, ahora):
    return c.estado == ESPERANDO and (c.intentos == 0 or c.proxima_consulta <= ahora)


def _espera_su_hora(c, ahora):
    return _fallo(c) and c.estado == ESPERANDO and not _por_comprobar(c, ahora)


def _reabrir(c, ahora):
    c.estado, c.motivo, c.proxima_consulta = ESPERANDO, "", ahora
    return c


def _guardar(existente, origen, lectura, usuario, contacto, ahora):
    if existente is None:
        nuevo = _nuevo(origen, lectura, usuario, contacto, ahora)
    elif _sin_comprobar(existente) or _espera_su_hora(existente, ahora):
        return existente
    elif _fallo(existente):
        nuevo = _reabrir(existente, ahora)
    else:
        nuevo = _completar(existente, lectura, ahora)
    nuevo.save()
    return nuevo


def registrar(origen, datos, usuario=None, contacto=None):
    lectura = _lectura(datos)
    ahora = timezone.now()
    clave = lectura.clave_rastreo
    try:
        with transaction.atomic():
            existente = Comprobante.objects.select_for_update().filter(clave_rastreo=clave).first() if clave else None
            if existente is not None and _repetida(existente):
                return _duplicado(origen, lectura, usuario, contacto, ahora)
            nuevo = _guardar(existente, origen, lectura, usuario, contacto, ahora)
    except IntegrityError:
        return _duplicado(origen, lectura, usuario, contacto, ahora)
    return comprobar(nuevo) if _por_comprobar(nuevo, ahora) else nuevo


def comprobar(pendiente):
    try:
        with transaction.atomic():
            c = Comprobante.objects.select_for_update().get(pk=pendiente.pk)
            if c.estado == ESPERANDO:
                _resolver(c)
    except Exception:
        logger.exception("Falló la comprobación de la transferencia %s; se agenda el siguiente intento", pendiente.pk)
        return tras_fallo(pendiente, timezone.now())
    if c.estado == ESPERANDO:
        agenda.programar(c)
    return c


def tras_fallo(pendiente, ahora):
    with transaction.atomic():
        c = Comprobante.objects.select_for_update().get(pk=pendiente.pk)
        if c.estado != ESPERANDO:
            return c
        siguiente = seguridad.proxima_consulta(c.aviso_en, c.intentos, ahora, plan())
        if siguiente is None:
            _cerrar(c, POR_REVISAR, f"{FALLO_AL_COMPROBAR} Ya se intentó las veces previstas: queda para recepción.")
        else:
            c.intentos, cuando = siguiente
            _cerrar(c, ESPERANDO, f"{FALLO_AL_COMPROBAR} Se volverá a comprobar a las {timezone.localtime(cuando, zona_negocio()):%H:%M}.", cuando)
    if c.estado == ESPERANDO:
        agenda.programar(c)
    return c


def resuelto_en_conciliacion(movimiento, usuario, titular=None, nota=""):
    if titular is not None:
        cambios = {"estado": APLICADO, "titular": titular, "motivo": f"Se aplicó a {titular.nombre_completo} desde Conciliación."}
    else:
        cambios = {"estado": DEVUELTO, "motivo": f"Se descartó en Conciliación: {nota}"}
    cambios["motivo"] = cambios["motivo"][:200]
    Comprobante.objects.filter(movimiento=movimiento, estado=POR_REVISAR).update(resuelto_por=usuario, resuelto_en=timezone.now(), proxima_consulta=None, **cambios)


def ligado_en_conciliacion(movimiento, otro, usuario):
    cambios = {"movimiento": otro, "resuelto_por": usuario, "resuelto_en": timezone.now(), "proxima_consulta": None}
    if otro.estado == MovimientoBancario.APLICADO:
        titular = otro.pago.titular
        cambios.update(estado=APLICADO, titular=titular, motivo=f"Se ligó a un pago ya aplicado a {titular.nombre_completo}."[:200])
    Comprobante.objects.filter(movimiento=movimiento, estado=POR_REVISAR).update(**cambios)


def detenido_por_parecido(movimiento, motivo):
    Comprobante.objects.filter(movimiento=movimiento, estado=POR_REVISAR).update(motivo=motivo[:200])


def pago_cancelado(movimiento_id):
    Comprobante.objects.filter(movimiento_id=movimiento_id, estado=APLICADO).update(
        estado=POR_REVISAR, titular=None, motivo="El pago se canceló", resuelto_por=None, resuelto_en=None
    )


def _cuentas_del_negocio():
    return tuple(CuentaBancaria.objects.filter(activa=True, tipo=CuentaBancaria.CLABE).values_list("clabe", flat=True))


def _resolver(c):
    cuentas = _cuentas_del_negocio()
    lectura = comprobante.Lectura(clave_rastreo=c.clave_rastreo, fecha=c.fecha, monto=c.monto_centavos, banco_emisor=c.emisor)
    preparacion = comprobante.preparar(lectura, cuentas)
    if preparacion.consulta is None:
        _cerrar(c, FALTA_DATO, " ".join(preparacion.preguntas) or SIN_CUENTA)
    else:
        resultado, paso = _consultar(c, cuentas, preparacion.consulta)
        _aplicar_paso(c, paso, resultado)
    bitacora("transferencia_comprobada", objeto=c, titular=c.titular_id, datos={"estado": c.estado, "intentos": c.intentos, "origen": c.origen, "importe": c.monto_centavos})


def _consultar(c, cuentas, consulta):
    def ya_usada(clave):
        return _clave_usada(clave, c)

    repetida = seguridad.antes_de_consultar(c.clave_rastreo, ya_usada)
    if repetida is not None:
        return None, repetida
    resultado = cep.consultar(**consulta)
    zona = zona_negocio()
    contexto = seguridad.Contexto(cuentas, timezone.localtime(c.aviso_en, zona), timezone.localtime(timezone.now(), zona), c.intentos, plan(), c.monto_centavos, ya_usada)
    return resultado, seguridad.tras_consulta(resultado, contexto)


def _aplicar_paso(c, paso, resultado):
    if paso.accion == seguridad.APLICAR:
        _aplicar(c, resultado)
    elif paso.accion == seguridad.REINTENTAR:
        c.intentos = paso.intento
        _cerrar(c, ESPERANDO, paso.motivo, paso.cuando)
    else:
        _cerrar(c, ESTADO_DE[paso.accion], paso.motivo)


def _cerrar(c, estado, motivo, proxima=None):
    c.estado, c.motivo, c.proxima_consulta = estado, motivo[:200], proxima
    c.save()


def _alumno(titular):
    return emparejar.Alumno(titular.pk, titular.matricula, titular.nombre_completo, titular.familia_id, titular.estado == Titular.ACTIVO)


def _por_matricula(matricula):
    titular = Titular.objects.filter(matricula=matricula).exclude(estado=Titular.RECHAZADO).first()
    return _alumno(titular) if titular else None


def _por_id(pk):
    titular = Titular.objects.filter(pk=pk).exclude(estado=Titular.RECHAZADO).first()
    return _alumno(titular) if titular else None


def _miembros(familia):
    return [_alumno(t) for t in Titular.objects.filter(familia_id=familia).exclude(estado=Titular.RECHAZADO)]


def _regla(cuenta):
    regla = ReglaPagador.objects.filter(cuenta_pagador=cuenta, activa=True).first()
    return emparejar.Regla(cuenta, regla.titular_id, regla.familia_id, regla.confirmaciones) if regla else None


def _datos_de_emparejar():
    negocio = Negocio.actual()
    return emparejar.Datos(
        buscar=_por_matricula, por_id=_por_id, familia=_miembros, pendientes=libro.pendientes_de, regla=_regla,
        orden=libro.orden_reparto(), longitud=negocio.longitud_matricula if negocio else 7,
        confirmaciones_confiable=parametro("confirmaciones_pagador_confiable"), aplicar_solo_por_pagador=bool(parametro("aplicar_solo_por_pagador")),
    )


def _guardar_lo_comprobado(c, resultado):
    ordenante = resultado.ordenante or cep.Cuenta()
    c.monto_centavos = resultado.monto
    c.referencia, c.concepto = resultado.referencia[:7], resultado.concepto[:40]
    c.cuenta_ordenante, c.nombre_ordenante = ordenante.cuenta[:18], ordenante.nombre[:150]


def _cuenta_del_beneficiario(resultado):
    clabe = re.sub(r"\D", "", resultado.beneficiario.cuenta if resultado.beneficiario else "")
    cuentas = list(CuentaBancaria.objects.filter(activa=True, tipo=CuentaBancaria.CLABE, clabe=clabe)[:2]) if clabe else []
    return cuentas[0] if len(cuentas) == 1 else None


def _aplicar(c, resultado):
    _guardar_lo_comprobado(c, resultado)
    cuenta = _cuenta_del_beneficiario(resultado)
    if cuenta is None:
        return _cerrar(c, POR_REVISAR, CUENTA_INCIERTA)
    emparejamiento = emparejar.emparejar(c.monto_centavos, resultado.referencia, resultado.concepto, c.cuenta_ordenante, _datos_de_emparejar())
    try:
        importacion = llegadas.recibir(ORIGEN, [llegadas.Aviso(**resultado.como_aviso())], cuenta=cuenta, aplicar=emparejamiento.aplicar)
    except (llegadas.ErrorLlegada, conciliacion.ErrorConciliacion) as error:
        return _cerrar(c, POR_REVISAR, f"El pago está comprobado, pero no se pudo registrar: {error}")
    movimiento = importacion.lista.select_related("pago__titular", "mismo_que__pago__titular", "parecido_a__pago__recibo", "parecido_a__importacion").first()
    if movimiento is None:
        return _cerrar(c, YA_REGISTRADO, "Esa transferencia ya estaba registrada. No se aplicó otra vez.")
    c.movimiento = movimiento
    estado, motivo = _desenlace(c, emparejamiento, movimiento)
    _cerrar(c, estado, motivo)


def _desenlace(c, emparejamiento, movimiento):
    voc = vocabulario()
    if movimiento.estado == MovimientoBancario.MISMO:
        return _ya_existia(c, emparejamiento, movimiento.mismo_que)
    if movimiento.estado != MovimientoBancario.APLICADO:
        if movimiento.parecido_a_id:
            return POR_REVISAR, conciliacion.texto_parecido(movimiento.parecido_a)
        return POR_REVISAR, _revision(emparejamiento, movimiento, voc)
    titular = c.titular = movimiento.pago.titular
    if not emparejamiento.aplicar or emparejamiento.alumno.id != titular.pk:
        return POR_REVISAR, f"El pago se aplicó a {titular.nombre_completo}, pero los datos no lo confirman. Revisa que sea correcto."
    _aprender(c, emparejamiento)
    return APLICADO, con_vocabulario(emparejamiento.motivo, voc)


def _ya_existia(c, emparejamiento, existente):
    c.movimiento = existente
    if existente.estado == MovimientoBancario.NO_COBRO:
        return POR_REVISAR, DESCARTADO
    if existente.estado != MovimientoBancario.APLICADO:
        return POR_REVISAR, "Esta transferencia ya aparece en el estado de cuenta y no se aplicó otra vez. Revísalo en Conciliación."
    titular = c.titular = existente.pago.titular
    if emparejamiento.aplicar and emparejamiento.alumno.id != titular.pk:
        return POR_REVISAR, f"Ya se había aplicado a {titular.nombre_completo}, pero los datos del comprobante apuntan a otra persona. Revisa que sea correcto."
    return APLICADO, f"Esta transferencia ya estaba registrada y se aplicó a {titular.nombre_completo}. No se aplicó otra vez."


def _revision(emparejamiento, movimiento, voc):
    detalle = "; ".join(movimiento.motivos_retencion) if movimiento.retenido else con_vocabulario(emparejamiento.motivo, voc)
    return f"{detalle} Revísalo en Conciliación."


def _aprender(c, emparejamiento):
    nueva = emparejar.aprender(_regla(c.cuenta_ordenante), c.cuenta_ordenante, emparejamiento.alumno, emparejamiento, emparejar.AUTOMATICA)
    if nueva is not None:
        ReglaPagador.objects.update_or_create(
            cuenta_pagador=nueva.cuenta,
            defaults={"titular_id": nueva.titular, "familia_id": nueva.familia, "confirmaciones": nueva.confirmaciones, "ultima_vez": timezone.now(), "activa": True},
        )
