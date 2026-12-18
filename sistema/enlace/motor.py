import contextlib
import datetime
import decimal
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import threading
import zlib

from django.db import DatabaseError, connection, connections, transaction
from django.db.models import Q
from proyecto import version

from nucleo import cifrado_enlace as cifrado

from . import textos
from .central import Central, Ocupado, RechazoCentral, SinRespuesta

logger = logging.getLogger(__name__)

TABLA = re.compile(r'\s*(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+"?(\w+)"?', re.IGNORECASE)
LOCALES = frozenset({
    "django_session",
    "cuentas_dispositivo",
    "cuentas_equiporecordado",
    "licencias_instalacion",
    "configuracion_avanceasistente",
    "envios_enviousado",
    "banco_cargatemporal",
    "banco_archivovigilado",
    "respaldos_respaldo",
    "actualizaciones_configuracion",
    "actualizaciones_llavedeuso",
    "actualizaciones_versionpublicada",
    "actualizaciones_descarga",
    "actualizaciones_rechazoreciente",
    "django_content_type",
    "auth_permission",
    "auth_group",
    "auth_group_permissions",
    "django_migrations",
})
PREFIJO_LOCAL = "_replica_"
TABLAS_DE_ARCHIVOS = frozenset({"caja_comprobanteretiro", "inventario_comprobanteinventario", "configuracion_marcanegocio", "enlace_archivo"})
INTENTOS = 8
TURNOS_REINTENTOS = 2


class _Hilo(threading.local):
    cuenta = 0
    turno = None
    en_fila = False


central = Central()
_hilo = _Hilo()
_fila_local = threading.Lock()
_esquema = None


class ErrorEnlace(DatabaseError):
    def __init__(self, mensaje=""):
        super().__init__(mensaje)
        self.mensaje = mensaje


class LlegasteTarde(ErrorEnlace):
    def __init__(self, mensaje=textos.TARDE):
        super().__init__(mensaje)


class SinTurno(ErrorEnlace):
    def __init__(self, mensaje=textos.SIN_TURNO):
        super().__init__(mensaje)


class SinCentral(ErrorEnlace):
    def __init__(self, mensaje=textos.SIN_CENTRAL):
        super().__init__(mensaje)


class Pendiente(ErrorEnlace):
    def __init__(self, mensaje=textos.INCIERTO):
        super().__init__(mensaje)


class VersionDistinta(ErrorEnlace):
    pass


class Detenido(ErrorEnlace):
    def __init__(self, mensaje=textos.DETENIDO):
        super().__init__(mensaje)


class Divergencia(Detenido):
    pass


class CentralMintio(Detenido):
    pass


class TodaviaNo(ErrorEnlace):
    pass


class NoDeterminista(Exception):
    pass


class Incierto(Exception):
    pass


def es_local(tabla):
    return tabla in LOCALES or tabla.startswith(PREFIJO_LOCAL)


def _modelos():
    from . import models

    return models


def _valor_a_json(valor):
    if valor is None or isinstance(valor, (str, float)) or (isinstance(valor, int) and not isinstance(valor, bool)):
        return valor
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, (bytes, bytearray, memoryview)):
        return {"b": bytes(valor).hex()}
    if isinstance(valor, decimal.Decimal):
        return {"d": str(valor)}
    if isinstance(valor, datetime.datetime):
        return {"dt": valor.isoformat()}
    if isinstance(valor, datetime.date):
        return {"da": valor.isoformat()}
    if isinstance(valor, datetime.time):
        return {"ti": valor.isoformat()}
    raise TypeError(f"Tipo de parámetro sin formato de réplica: {type(valor).__name__}")


def _valor_de_json(valor):
    if not isinstance(valor, dict):
        return valor
    (tipo, texto), = valor.items()
    return {
        "b": bytes.fromhex,
        "d": decimal.Decimal,
        "dt": datetime.datetime.fromisoformat,
        "da": datetime.date.fromisoformat,
        "ti": datetime.time.fromisoformat,
    }[tipo](texto)


def codificar_parametros(params, many):
    if params is None:
        return None
    if many:
        return [codificar_parametros(fila, False) for fila in params]
    if isinstance(params, dict):
        return {"m": {k: _valor_a_json(v) for k, v in params.items()}}
    return [_valor_a_json(v) for v in params]


def decodificar_parametros(params, many):
    if params is None:
        return None
    if many:
        return [decodificar_parametros(fila, False) for fila in params]
    if isinstance(params, dict):
        return {k: _valor_de_json(v) for k, v in params["m"].items()}
    return [_valor_de_json(v) for v in params]


def empaquetar_sentencias(paquete):
    return zlib.compress(json.dumps(paquete, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def desempaquetar_sentencias(datos):
    return json.loads(zlib.decompress(datos))


def consultar_activo(cruda):
    try:
        return cruda.execute("SELECT 1 FROM _replica_estado WHERE id = 1").fetchone() is not None
    except sqlite3.OperationalError:
        return False


def activo():
    return connection.enlace_esta_activo()


def exigir_apagado():
    if activo():
        raise ErrorEnlace(textos.BLOQUEADO)


def refrescar(conexion=connection):
    conexion.enlace_activo = None


def suspender(sender=None, using="default", **_):
    connections[using].enlace_suspendido = True


def reanudar(sender=None, using="default", **_):
    olvidar_esquema()
    conexion = connections[using]
    conexion.enlace_suspendido = False
    refrescar(conexion)


def esquema_local():
    global _esquema
    if _esquema is None:
        with connection.cursor() as cursor:
            cursor.execute("SELECT app, name FROM django_migrations")
            nombres = sorted(f"{app}.{nombre}" for app, nombre in cursor.fetchall())
        _esquema = hashlib.sha256("\n".join(nombres).encode()).digest()[:8]
    return _esquema


def olvidar_esquema():
    global _esquema
    _esquema = None


def numero_de_version(texto):
    try:
        return tuple(int(parte) for parte in texto.split("."))
    except ValueError:
        return (0,)


def publicaciones():
    return _hilo.cuenta


def estado():
    return _modelos().Estado.objects.filter(pk=1).first()


def _version_nueva_en_red(est):
    return bytes(est.esquema_red) != esquema_local() and numero_de_version(est.version_red) > numero_de_version(version.actual())


def estado_actual():
    est = estado()
    if est.detenido == "version_vieja" and numero_de_version(est.version_red) <= numero_de_version(version.actual()):
        _modelos().Estado.objects.filter(pk=1).update(detenido="", detalle="")
        est.detenido, est.detalle = "", ""
    return est


def _error_de_detencion(est):
    if est.detenido == "version_vieja":
        return VersionDistinta(textos.VERSION_VIEJA.format(v=est.version_red))
    if est.detenido == "fuera":
        return Detenido(textos.FUERA)
    return {"central_mintio": CentralMintio, "divergencia": Divergencia}.get(est.detenido, Detenido)(textos.DETENIDO)


def _para_escribir():
    est = estado_actual()
    if est.detenido:
        raise _error_de_detencion(est)
    if est.pendiente:
        raise Pendiente()
    if _version_nueva_en_red(est):
        raise VersionDistinta(textos.VERSION_VIEJA.format(v=est.version_red))
    return est


def _aparte(sentencia, parametros):
    connection.ensure_connection()
    cruda = connection.connection
    with connection.wrap_database_errors:
        cruda.rollback()
        cruda.execute("BEGIN IMMEDIATE")
        cruda.execute(sentencia, parametros)
        cruda.commit()


def detener(motivo, detalle):
    _aparte("UPDATE _replica_estado SET detenido = ?, detalle = ? WHERE id = 1", [motivo, detalle[:300]])


def _dejar_pendiente(entrada):
    _aparte("UPDATE _replica_estado SET pendiente = ? WHERE id = 1", [entrada])


def llave_de_epoca(epoca):
    fila = _modelos().Llave.objects.filter(epoca=epoca).first()
    return None if fila is None else bytes(fila.llave)


def guardar_llave(epoca, llave):
    _modelos().Llave.objects.update_or_create(epoca=epoca, defaults={"llave": llave})


def _pub_firma_de(equipo_id, seq):
    vigentes = _modelos().Equipo.objects.filter(id=equipo_id, desde__lte=seq).filter(Q(hasta__isnull=True) | Q(hasta__gte=seq))
    pub = vigentes.values_list("pub_firma", flat=True).first()
    return None if pub is None else bytes(pub)


def _llave_o_envoltura(equipo, negocio):
    def buscar(epoca, envolturas):
        conocida = llave_de_epoca(epoca)
        if conocida is not None or equipo.id not in envolturas:
            return conocida
        llave = cifrado.desenvolver(envolturas[equipo.id], equipo.kem, cifrado.contexto_envoltura(negocio, epoca, equipo.id))
        guardar_llave(epoca, llave)
        return llave

    return buscar


def _avanzar(seq, entrada):
    huella = cifrado.huella(entrada)
    m = _modelos()
    m.Estado.objects.filter(pk=1).update(seq=seq, cabeza=huella)
    m.EntradaGuardada.objects.create(seq=seq, huella=huella, entrada=entrada)


def publicar_entrada(est, tipo, epoca, claro, envolturas=None, llave=None):
    from . import llaves

    llave = llave if llave is not None else llave_de_epoca(est.epoca)
    entrada = cifrado.sellar_entrada(tipo, bytes(est.negocio), epoca, llave, est.seq + 1, bytes(est.cabeza), llaves.equipo(), esquema_local(), claro, envolturas)
    try:
        respuesta = central.anexar(entrada, turno=_hilo.turno)
    except SinRespuesta as error:
        # El turno se olvida sin soltarlo: la entrada en camino aún puede entrar y debe hacerlo protegida por él.
        _hilo.turno = None
        _dejar_pendiente(entrada)
        raise SinCentral(textos.INCIERTO) from error
    if respuesta["estado"] == "base_vieja" and respuesta["seq"] < est.seq:
        detener("central_mintio", "Central dice tener menos entradas de las que esta computadora ya confirmó.")
        raise CentralMintio(textos.DETENIDO)
    if respuesta["estado"] in ("base_vieja", "en_turno"):
        raise LlegasteTarde()
    _hilo.turno = None
    _avanzar(est.seq + 1, entrada)
    _hilo.cuenta = publicaciones() + 1
    return entrada


def publicar_cambio(est, tipo, epoca, claro, envolturas=None, llave=None):
    from . import llaves

    entrada = publicar_entrada(est, tipo, epoca, claro, envolturas, llave)
    _aplicar_por_tipo(cifrado.leer_encabezado(entrada), claro, llaves.equipo())


def publicar(captura):
    est = _para_escribir()
    paquete = {"s": captura.sentencias, "c": captura.cambios_totales(), "v": version.actual()}
    publicar_entrada(est, cifrado.DATOS, est.epoca, empaquetar_sentencias(paquete))


def reintentar(operacion, al_reintentar=None, puede=None):
    try:
        return operacion()
    except LlegasteTarde:
        if _hilo.en_fila or (puede is not None and not puede()):
            raise
    return _con_turno(operacion, al_reintentar, puede)


@contextlib.contextmanager
def _fila_del_equipo():
    if _hilo.en_fila:
        yield
        return
    with _fila_local:
        _hilo.en_fila = True
        try:
            yield
        finally:
            _hilo.en_fila = False


def _con_turno(operacion, al_reintentar, puede):
    ficha = secrets.token_hex(16)
    ejecuciones, turnos_perdidos = 1, 0
    with _fila_del_equipo():
        while ejecuciones < INTENTOS and turnos_perdidos <= TURNOS_REINTENTOS:
            ejecuciones += 1
            try:
                return _una_vuelta_con_turno(ficha, operacion, al_reintentar)
            except LlegasteTarde:
                turnos_perdidos += _hilo.turno is not None
                if puede is not None and not puede():
                    raise
            finally:
                _soltar_turno_sin_gastar()
    raise SinTurno()


def _una_vuelta_con_turno(ficha, operacion, al_reintentar):
    turno = _pedir_turno(ficha)
    _hilo.turno = turno.token
    if turno.cabeza > estado().seq:
        alcanzar_o_detener()
    if al_reintentar is not None:
        al_reintentar()
    return operacion()


def _pedir_turno(ficha):
    for ultimo in (False, True):
        try:
            return central.turno(ficha)
        except Ocupado as error:
            raise SinTurno() from error
        except RechazoCentral as error:
            raise SinCentral() from error
        except SinRespuesta as error:
            if ultimo:
                raise SinCentral() from error


def _soltar_turno_sin_gastar():
    token, _hilo.turno = _hilo.turno, None
    if token is None:
        return
    try:
        central.soltar(token)
    except (SinRespuesta, RechazoCentral):
        logger.warning("No se pudo soltar el turno; vencerá solo.", exc_info=True)


def alcanzar_o_detener():
    try:
        alcanzar()
    except cifrado.ErrorEntrada as error:
        raise Detenido() from error


def _preparar_escritura():
    if estado().pendiente:
        resolver_pendiente()
    _para_escribir()


def cerrar_unidad():
    if connection.enlace_cursor_unico is not None:
        connection.confirmar_unica()


def escribir(funcion, al_reintentar=None):
    if not activo():
        return funcion()
    if connection.in_atomic_block:
        raise RuntimeError("escribir() debe ser la transacción más externa.")
    _preparar_escritura()

    def una_transaccion():
        with transaction.atomic():
            return funcion()

    try:
        return reintentar(una_transaccion, al_reintentar)
    finally:
        cerrar_unidad()


def tarea(funcion, *argumentos):
    if not activo():
        return funcion(*argumentos)
    _preparar_escritura()
    try:
        return reintentar(lambda: funcion(*argumentos))
    finally:
        cerrar_unidad()


def reproducir(cursor, paquete):
    cruda = connection.connection
    inicio = cruda.total_changes
    for sql, params, many, cambios, error in paquete["s"]:
        valores = decodificar_parametros(params, many)
        antes = cruda.total_changes
        try:
            if many:
                cursor.executemany(sql, valores)
            else:
                cursor.execute(sql, valores)
        except Exception as fallo:
            if error != type(fallo).__name__:
                raise Divergencia(f"La sentencia falló distinto: {sql[:80]}") from fallo
            continue
        if cursor.description is not None:
            cursor.fetchall()
        if error is not None or (cambios is not None and cruda.total_changes - antes != cambios):
            raise Divergencia(f"La sentencia cambió otra cantidad de filas: {sql[:80]}")
    if cruda.total_changes - inicio != paquete["c"]:
        raise Divergencia("La transacción cambió otra cantidad de filas.")


def alcanzar():
    est = estado_actual()
    if est.detenido:
        raise _error_de_detencion(est)
    try:
        recibidas = central.entradas(est.seq)
    except SinRespuesta as error:
        raise SinCentral() from error
    if not recibidas or cifrado.huella(recibidas[0]) != bytes(est.cabeza):
        detener("central_mintio", "Central no muestra la última entrada que esta computadora confirmó: retroceso o bifurcación.")
        raise CentralMintio(textos.DETENIDO)
    aplicadas = 0
    for entrada in recibidas[1:]:
        if not aplicar(entrada):
            break
        aplicadas += 1
    return aplicadas


def aplicar(entrada):
    connection.enlace_aplicando = True
    try:
        with transaction.atomic():
            return _aplicar_en_transaccion(entrada)
    except cifrado.ErrorEntrada as error:
        detener("fuera" if error.motivo == "epoca_desconocida" else "central_mintio", error.motivo)
        raise
    except CentralMintio as error:
        detener("central_mintio", error.mensaje)
        raise
    except Divergencia as error:
        detener("divergencia", error.mensaje)
        raise
    finally:
        connection.enlace_aplicando = False


def _ya_aplicada(enc, entrada):
    guardada = _modelos().EntradaGuardada.objects.filter(seq=enc.seq).first()
    if guardada is None or bytes(guardada.huella) != cifrado.huella(entrada):
        raise CentralMintio("Central mostró una entrada distinta de una que ya estaba aplicada.")


def _aplicar_en_transaccion(entrada):
    from . import llaves

    est = estado()
    enc = cifrado.leer_encabezado(entrada)
    if enc.seq <= est.seq:
        _ya_aplicada(enc, entrada)
        return True
    negocio, equipo = bytes(est.negocio), llaves.equipo()
    enc, _, claro = cifrado.abrir_entrada(entrada, negocio, est.seq + 1, bytes(est.cabeza), _pub_firma_de, _llave_o_envoltura(equipo, negocio))
    if not _aplicar_por_tipo(enc, claro, equipo):
        return False
    _avanzar(enc.seq, entrada)
    return True


def _aplicar_por_tipo(enc, claro, equipo):
    try:
        if enc.tipo == cifrado.DATOS:
            return _aplicar_datos(enc, claro)
        if enc.tipo == cifrado.ALTA:
            _aplicar_alta(enc, json.loads(claro)["equipo"])
        elif enc.tipo == cifrado.BAJA:
            _aplicar_baja(enc, bytes.fromhex(json.loads(claro)["quita"]), equipo)
        elif enc.tipo == cifrado.CONTROL:
            return _aplicar_control(json.loads(claro))
        else:
            raise cifrado.ErrorEntrada("genesis_invalido")
    except (KeyError, TypeError) as error:
        raise cifrado.ErrorEntrada("formato_desconocido") from error
    return True


def _parar_por_version(v, esquema):
    _modelos().Estado.objects.filter(pk=1).update(
        detenido="version_vieja", detalle=textos.VERSION_VIEJA.format(v=v)[:300], version_red=v[:20], esquema_red=esquema
    )
    return False


def _aplicar_datos(enc, claro):
    paquete = desempaquetar_sentencias(claro)
    if enc.esquema != esquema_local() and numero_de_version(paquete.get("v", "")) > numero_de_version(version.actual()):
        return _parar_por_version(paquete["v"], enc.esquema)
    with connection.cursor() as cursor:
        reproducir(cursor, paquete)
    tablas = {coincidencia.group(1) for sentencia in paquete["s"] if (coincidencia := TABLA.match(sentencia[0]))}
    if "auditoria_evento" in tablas:
        transaction.on_commit(anclar_ultimo_evento, robust=True)
    if tablas & TABLAS_DE_ARCHIVOS:
        transaction.on_commit(_traer_archivos, robust=True)
    return True


def anclar_ultimo_evento():
    from auditoria import ancla
    from auditoria.models import Evento

    ultimo = Evento.objects.order_by("-numero").first()
    if ultimo is not None:
        ancla.escribir(ultimo.numero, ultimo.sello, ultimo.momento.isoformat())


def _traer_archivos():
    from . import archivos

    archivos.traer_faltantes()


def _aplicar_alta(enc, nuevo):
    _modelos().Equipo.objects.create(
        id=bytes.fromhex(nuevo["id"]),
        pub_firma=bytes.fromhex(nuevo["pub_firma"]),
        pub_kem=bytes.fromhex(nuevo["pub_kem"]),
        nombre=nuevo["nombre"][:40],
        instalacion=nuevo.get("instalacion", ""),
        desde=enc.seq + 1,
    )


def _aplicar_baja(enc, quitada, equipo):
    m = _modelos()
    m.Equipo.objects.filter(id=quitada).update(hasta=enc.seq - 1)
    m.Estado.objects.filter(pk=1).update(epoca=enc.epoca)
    if quitada == equipo.id:
        m.Estado.objects.filter(pk=1).update(detenido="fuera", detalle=textos.FUERA)


def _aplicar_control(anuncio):
    v, esquema = anuncio["version"], bytes.fromhex(anuncio["esquema"])
    _modelos().Estado.objects.filter(pk=1).update(version_red=v[:20], esquema_red=esquema)
    if esquema != esquema_local() and numero_de_version(v) > numero_de_version(version.actual()):
        return _parar_por_version(v, esquema)
    return True


def resolver_pendiente():
    pendiente = estado().pendiente
    if pendiente is None:
        return None
    pendiente = bytes(pendiente)
    try:
        if _reenviar(pendiente)["estado"] == "en_turno":
            return "sigue_pendiente"
    except (SinRespuesta, SinTurno, SinCentral):
        return "sigue_pendiente"
    alcanzar()
    m = _modelos()
    guardada = m.EntradaGuardada.objects.filter(seq=cifrado.leer_encabezado(pendiente).seq).first()
    entro = guardada is not None and bytes(guardada.huella) == cifrado.huella(pendiente)
    m.Estado.objects.filter(pk=1).update(pendiente=None, aviso=textos.ENTRO if entro else textos.DESCARTADA)
    return "entro" if entro else "descartada"


def _reenviar(pendiente):
    respuesta = central.anexar(pendiente)
    if respuesta["estado"] != "en_turno":
        return respuesta
    with _fila_del_equipo():
        _hilo.turno = _pedir_turno(secrets.token_hex(16)).token
        try:
            respuesta = central.anexar(pendiente, turno=_hilo.turno)
            if respuesta["estado"] in ("aceptada", "ya_estaba"):
                _hilo.turno = None
            return respuesta
        except SinRespuesta:
            _hilo.turno = None
            raise
        finally:
            _soltar_turno_sin_gastar()


def anunciar_version():
    est = estado()
    if bytes(est.esquema_red) == esquema_local() or numero_de_version(est.version_red) >= numero_de_version(version.actual()):
        return

    def publicar_anuncio():
        claro = json.dumps({"version": version.actual(), "esquema": esquema_local().hex()}).encode()
        est = estado()
        publicar_entrada(est, cifrado.CONTROL, est.epoca, claro)
        _modelos().Estado.objects.filter(pk=1).update(version_red=version.actual(), esquema_red=esquema_local())

    escribir(publicar_anuncio)
