import base64
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from auditoria.models import Evento
from auditoria.servicios import registrar
from nucleo import licencia, sobre
from proyecto import version

from . import cliente, llaves, politica, reloj
from .models import Instalacion

logger = logging.getLogger(__name__)

CONTEXTO_LLAVE = "licencias|llave"
HORAS_ENTRE_AVISOS_DE_RELOJ = 6
CLAVE_BANDA = "licencias-situacion-banda"
SEGUNDOS_BANDA = 60

ultimo_intento_real = None


@dataclass(frozen=True)
class Situacion:
    estado: str
    motivo: str
    vence: datetime | None
    limite: datetime | None
    negocio: str = ""
    faltan: int | None = None


def _clave_secreta():
    return sobre.derivar(bytes(settings.CLAVE_SECRETOS), "licencias")


def _bytes_publicos(privada):
    return privada.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def _fila_nueva():
    privada = Ed25519PrivateKey.generate()
    secreto = base64.b64encode(privada.private_bytes_raw()).decode("ascii")
    ahora = reloj.ahora()
    return Instalacion(
        pk=1,
        llave_cifrada=sobre.cifrar_texto(_clave_secreta(), secreto, CONTEXTO_LLAVE),
        huella=licencia.huella(_bytes_publicos(privada)),
        primer_arranque=ahora,
        mayor_momento=ahora,
        ultimo_reloj=ahora,
    )


def instalacion():
    fila = Instalacion.objects.filter(pk=1).first()
    if fila is None:
        Instalacion.objects.bulk_create([_fila_nueva()], ignore_conflicts=True)
        fila = Instalacion.objects.get(pk=1)
    return fila


def identidad():
    fila = instalacion()
    secreto = sobre.descifrar_texto(
        _clave_secreta(), fila.llave_cifrada, CONTEXTO_LLAVE
    )
    return fila.huella, Ed25519PrivateKey.from_private_bytes(base64.b64decode(secreto))


def _avisar_reloj_atrasado(actual, anterior):
    desde = timezone.now() - timedelta(hours=HORAS_ENTRE_AVISOS_DE_RELOJ)
    if not Evento.objects.filter(accion="reloj_atrasado", momento__gte=desde).exists():
        registrar(
            "reloj_atrasado",
            datos={
                "reloj": licencia.texto_de(actual),
                "ultimo_reloj": licencia.texto_de(anterior),
            },
        )


def _efectivo(fila):
    actual = reloj.ahora()
    avance = actual - fila.ultimo_reloj
    efectivo = fila.mayor_momento + max(avance, timedelta(0))
    if avance < -politica.TOLERANCIA_RELOJ:
        _avisar_reloj_atrasado(actual, fila.ultimo_reloj)
    if avance > politica.PASO_RELOJ or avance < timedelta(0):
        Instalacion.objects.filter(pk=1, ultimo_reloj=fila.ultimo_reloj).update(
            mayor_momento=efectivo, ultimo_reloj=actual
        )
        fila.mayor_momento, fila.ultimo_reloj = efectivo, actual
    return efectivo


def momento_efectivo():
    return _efectivo(instalacion())


def _guardado(texto, tipo, claves):
    if not texto:
        return None
    try:
        return licencia.abrir(json.loads(texto), claves, tipo)
    except (ValueError, RecursionError, licencia.LicenciaInvalida):
        return None


def _antes(una, otra):
    return licencia.momento_de(una) < licencia.momento_de(otra)


def _revocada(fila, claves, vigente):
    revocacion = _guardado(fila.revocacion, "revocacion", claves)
    if revocacion is None or revocacion["instalacion"] != fila.huella:
        return False
    return vigente is None or not _antes(revocacion["emitida"], vigente["emitida"])


def _de_licencia(fila, vigente):
    vence = licencia.momento_de(vigente["vence"])
    limite = vence + timedelta(days=vigente["dias_gracia"])
    t = _efectivo(fila)
    negocio = vigente["negocio"]
    if t <= vence:
        return Situacion("vigente", "", vence, limite, negocio)
    if t <= limite:
        return Situacion("gracia", "", vence, limite, negocio, (limite - t).days)
    return Situacion("solo_consulta", "vencida", vence, limite, negocio)


def _sin_licencia(fila):
    limite = fila.primer_arranque + timedelta(days=politica.DIAS_PARA_ACTIVAR)
    t = _efectivo(fila)
    if t <= limite:
        return Situacion("por_activar", "", None, limite, faltan=(limite - t).days)
    return Situacion("solo_consulta", "sin_licencia", None, limite)


def _llaves():
    try:
        return llaves.publicas()
    except ImproperlyConfigured:
        return None


def _leer():
    claves = _llaves()
    if claves is None:
        return Situacion("solo_consulta", "llaves", None, None), None
    if not claves:
        return Situacion("libre", "", None, None), None
    fila = instalacion()
    vigente = _guardado(fila.documento, "licencia", claves)
    if vigente is not None and vigente["instalacion"] != fila.huella:
        vigente = None
    if _revocada(fila, claves, vigente):
        return Situacion("solo_consulta", "revocada", None, None), None
    if vigente is not None:
        return _de_licencia(fila, vigente), vigente
    return _sin_licencia(fila), None


def situacion():
    return _leer()[0]


def permiso_de_equipos():
    actual, carga = _leer()
    if actual.estado not in ("vigente", "gracia"):
        return actual.estado, None
    return actual.estado, licencia.equipos_de(carga["modulos"])


def equipos_permitidos():
    return permiso_de_equipos()[1]


def situacion_para_banda():
    ahora = reloj.ahora()
    guardada = cache.get(CLAVE_BANDA)
    if guardada is not None and timedelta(0) <= ahora - guardada[0] < timedelta(seconds=SEGUNDOS_BANDA):
        return guardada[1]
    calculada = situacion()
    cache.set(CLAVE_BANDA, (ahora, calculada), SEGUNDOS_BANDA)
    return calculada


def olvidar_situacion_de_banda():
    cache.delete(CLAVE_BANDA)


def de_la_peticion(request):
    if not hasattr(request, "situacion_licencia"):
        request.situacion_licencia = situacion()
    return request.situacion_licencia


def permite_escribir():
    return situacion().estado != "solo_consulta"


def _abrir_propio(fila, documento, tipo, claves):
    carga = licencia.abrir(documento, claves, tipo)
    if carga["instalacion"] != fila.huella:
        raise licencia.LicenciaInvalida("ajena")
    guardada = _guardado(fila.documento, "licencia", claves)
    if guardada is not None and _antes(carga["emitida"], guardada["emitida"]):
        raise licencia.LicenciaInvalida("antigua")
    return carga


def _guardar_licencia(documento):
    fila = instalacion()
    claves = _llaves() or ()
    carga = _abrir_propio(fila, documento, "licencia", claves)
    revocacion = _guardado(fila.revocacion, "revocacion", claves)
    if revocacion is not None and _antes(revocacion["emitida"], carga["emitida"]):
        fila.revocacion = ""
    fila.documento = json.dumps(documento, sort_keys=True)
    emitida = licencia.momento_de(carga["emitida"])
    if emitida > fila.mayor_momento:
        fila.mayor_momento, fila.ultimo_reloj = emitida, reloj.ahora()
    fila.save(
        update_fields=["documento", "revocacion", "mayor_momento", "ultimo_reloj"]
    )
    registrar(
        "licencia_instalada", datos={"serie": carga["serie"], "vence": carga["vence"]}
    )


def instalar(documento):
    try:
        with transaction.atomic():
            _guardar_licencia(documento)
    except licencia.LicenciaInvalida as error:
        registrar("licencia_rechazada", datos={"motivo": error.motivo})
        raise
    finally:
        olvidar_situacion_de_banda()
    return situacion()


def _guardar_revocacion(documento):
    fila = instalacion()
    claves = _llaves() or ()
    _abrir_propio(fila, documento, "revocacion", claves)
    fila.revocacion = json.dumps(documento, sort_keys=True)
    fila.save(update_fields=["revocacion"])
    registrar("licencia_revocada")


def anotar_revocacion(documento):
    try:
        with transaction.atomic():
            _guardar_revocacion(documento)
    except licencia.LicenciaInvalida as error:
        registrar("licencia_rechazada", datos={"motivo": error.motivo})
        raise
    finally:
        olvidar_situacion_de_banda()


def _anotar_intento(resultado):
    Instalacion.objects.filter(pk=1).update(
        ultimo_intento=reloj.ahora(), ultimo_resultado=resultado
    )
    return resultado


def _cuerpo_firmado(tipo, huella, privada, adicional, momento, campos=None):
    sello = secrets.token_hex(16)
    carga = {
        **(campos or {}),
        "formato": licencia.FORMATO,
        "producto": licencia.PRODUCTO,
        "tipo": tipo,
        "instalacion": huella,
        "momento": licencia.texto_de(momento),
        "sello": sello,
        "version": version.actual(),
    }
    return {**adicional, **licencia.firmar(carga, privada)}, sello


def _intentar(ruta, tipo, huella, privada, adicional, momento, campos=None, limite=None):
    cuerpo, sello = _cuerpo_firmado(tipo, huella, privada, adicional, momento, campos)
    opciones = {} if limite is None else {"limite": limite}
    estado, respuesta = cliente.enviar(ruta, cuerpo, **opciones)
    return estado, respuesta, sello


def _enviar_firmado(ruta, tipo, huella, privada, adicional, campos=None, limite=None):
    momento = momento_efectivo()
    estado, respuesta, sello = _intentar(
        ruta, tipo, huella, privada, adicional, momento, campos, limite
    )
    if estado == 403:
        hora = cliente.hora_central()
        if hora is not None and abs(hora - momento) > politica.DESFASE_PARA_REINTENTO:
            estado, respuesta, sello = _intentar(
                ruta, tipo, huella, privada, adicional, hora, campos, limite
            )
    return estado, respuesta, sello


def cuerpo_firmado(accion, datos):
    huella, privada = identidad()
    cuerpo, _ = _cuerpo_firmado(
        "servicio", huella, privada, {"instalacion": huella}, momento_efectivo(),
        {"accion": accion, "datos": datos},
    )
    return cuerpo


def negocio_de_licencia():
    actual, carga = _leer()
    return carga["negocio"] if actual.estado in ("vigente", "gracia") else None


def _aplicar_acuse(acuse, sello, huella):
    try:
        carga = licencia.abrir(acuse, _llaves() or (), "acuse")
        if carga["instalacion"] != huella or carga["sello"] != sello:
            raise licencia.LicenciaInvalida("acuse")
    except licencia.LicenciaInvalida:
        registrar("licencia_rechazada", datos={"motivo": "acuse"})
        return False
    hora = licencia.momento_de(carga["hora"])
    with transaction.atomic():
        fila = instalacion()
        antes = _efectivo(fila)
        Instalacion.objects.filter(pk=1).update(
            mayor_momento=hora, ultimo_reloj=reloj.ahora()
        )
        if abs(hora - antes) > politica.TOLERANCIA_RELOJ:
            registrar(
                "reloj_ajustado",
                datos={
                    "antes": licencia.texto_de(antes),
                    "despues": licencia.texto_de(hora),
                },
            )
    olvidar_situacion_de_banda()
    return True


def _recibir(estado, respuesta, sello, huella, exitosa):
    if estado != 200:
        return "rechazada"
    Instalacion.objects.filter(pk=1).update(activada=True)
    if "acuse" in respuesta:
        _aplicar_acuse(respuesta["acuse"], sello, huella)
    resultado = respuesta.get("resultado")
    try:
        if resultado == exitosa:
            instalar(respuesta.get("documento"))
        elif resultado == "revocada" and exitosa == "renovada":
            anotar_revocacion(respuesta.get("documento"))
        elif resultado != "pago_pendiente":
            return "rechazada"
    except licencia.LicenciaInvalida:
        return "rechazada"
    return resultado


def _sin_llaves():
    claves = _llaves()
    return "llaves" if claves is None else "apagada" if not claves else None


def renovar():
    if (motivo := _sin_llaves()) is not None:
        return motivo
    huella, privada = identidad()
    try:
        estado, respuesta, sello = _enviar_firmado(
            "/v1/renovar", "renovacion", huella, privada, {"instalacion": huella}
        )
    except cliente.SinConexion:
        return _anotar_intento("sin_conexion")
    return _anotar_intento(_recibir(estado, respuesta, sello, huella, "renovada"))


def activar(codigo):
    if (motivo := _sin_llaves()) is not None:
        return motivo
    huella, privada = identidad()
    llave_publica = base64.b64encode(_bytes_publicos(privada)).decode("ascii")
    try:
        estado, respuesta, sello = _enviar_firmado(
            "/v1/activar",
            "activacion",
            huella,
            privada,
            {"codigo": codigo, "llave_publica": llave_publica},
        )
    except cliente.SinConexion:
        return "sin_conexion"
    return _recibir(estado, respuesta, sello, huella, "activada")


def servicios_disponibles():
    return (
        _sin_llaves() is None
        and cliente.central().startswith("https://")
        and instalacion().activada
    )


def _pedir_firmado(ruta, accion, datos, adjunto, limite):
    if not servicios_disponibles():
        return 0, {}
    huella, privada = identidad()
    adicional = {"instalacion": huella}
    if adjunto is not None:
        adicional["adjunto"] = base64.b64encode(adjunto).decode("ascii")
    estado, respuesta, sello = _enviar_firmado(
        ruta, "servicio", huella, privada, adicional, {"accion": accion, "datos": datos}, limite
    )
    if estado == 200 and not _aplicar_acuse(respuesta.get("acuse"), sello, huella):
        return 0, {}
    return estado, respuesta


def pedir(ruta, accion, datos, adjunto=None, limite=None):
    try:
        return _pedir_firmado(ruta, accion, datos, adjunto, limite)
    except cliente.SinConexion:
        return 0, {}
    except Exception:
        logger.exception("Falló la petición de servicio %s a Central", accion)
        return 0, {}


def _paso_tiempo_real(transcurrido):
    segundos = politica.HORAS_ENTRE_RENOVACIONES * 3600
    return transcurrido - ultimo_intento_real >= segundos


def _toca_renovar(fila):
    ahora = reloj.ahora()
    if fila.ultimo_intento is None or ahora < fila.ultimo_intento:
        return True
    return ahora - fila.ultimo_intento >= timedelta(
        hours=politica.HORAS_ENTRE_RENOVACIONES
    )


def tarea_renovar(hoy):
    if (motivo := _sin_llaves()) is not None:
        return (
            "licencias apagadas en este programa"
            if motivo == "apagada"
            else "el archivo de llaves de la licencia está dañado"
        )
    global ultimo_intento_real
    transcurrido = reloj.transcurrido()
    if ultimo_intento_real is None:
        ultimo_intento_real = transcurrido
    fila = instalacion()
    if not fila.activada:
        return "la licencia todavía no se activa en Central"
    if not (_toca_renovar(fila) or _paso_tiempo_real(transcurrido)):
        return "todavía no toca renovar la licencia"
    ultimo_intento_real = transcurrido
    return f"renovación de la licencia: {renovar()}"
