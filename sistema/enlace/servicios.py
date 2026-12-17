import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from auditoria.servicios import registrar
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from licencias import servicios as licencias
from proyecto import version

from nucleo import cifrado_enlace as cifrado
from nucleo import sobre

from . import foto, llaves, motor, textos
from .central import RechazoCentral, SinRespuesta
from .motor import ErrorEnlace, TodaviaNo

logger = logging.getLogger(__name__)

CLAVE_CODIGO = "enlace_codigo"
CLAVE_UNION = "enlace_union"
LARGO_NOMBRE = 40
VIGENTES = ("vigente", "gracia")


@dataclass(frozen=True)
class EquipoVista:
    id_hex: str
    id_corto: str
    nombre: str
    desde: int
    propio: bool


@dataclass(frozen=True)
class Resumen:
    activo: bool
    huella_corta: str
    al_dia: bool
    conectado: bool
    detenido: str
    detalle: str
    aviso: str
    equipos: list
    tope: int | None
    puede_encender: bool
    motivo: str


@dataclass(frozen=True)
class Hoja:
    clave_texto: str
    negocio: str
    huella_corta: str
    fecha: datetime


@dataclass(frozen=True)
class Codigo:
    texto: str
    vence: datetime


def _id_corto(identificador):
    numero = int.from_bytes(identificador[:5], "big")
    letras = "".join(cifrado.ALFABETO[(numero >> (5 * i)) & 31] for i in range(8))
    return f"{letras[:4]}-{letras[4:]}"


def _hay_licencia():
    return licencias.situacion().estado in VIGENTES and licencias.servicios_disponibles() and licencias.negocio_de_licencia() is not None


def _exigir_licencia():
    if not _hay_licencia():
        raise ErrorEnlace(textos.SIN_LICENCIA)


def _negocio_de_licencia():
    try:
        return uuid.UUID(licencias.negocio_de_licencia()).bytes
    except (TypeError, ValueError) as error:
        raise ErrorEnlace(textos.SIN_LICENCIA) from error


def _exigir_activo():
    _exigir_licencia()
    if not motor.activo():
        raise ErrorEnlace(textos.SIN_COMPARTIR)


def _nombre_valido(nombre):
    limpio = " ".join(str(nombre).split())
    if not 1 <= len(limpio) <= LARGO_NOMBRE:
        raise ErrorEnlace(f"El nombre de la computadora debe tener entre 1 y {LARGO_NOMBRE} letras.")
    return limpio


def _json(objeto):
    return json.dumps(objeto, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _equipo_json(equipo, nombre, instalacion):
    return {"id": equipo.id.hex(), "pub_firma": equipo.pub_firma.hex(), "pub_kem": equipo.pub_kem.hex(), "nombre": nombre, "instalacion": instalacion}


def _de_central(operacion):
    try:
        return operacion()
    except SinRespuesta as error:
        raise ErrorEnlace(textos.SIN_CONEXION) from error


def _vigentes():
    from .models import Equipo

    return list(Equipo.objects.filter(hasta__isnull=True).order_by("desde", "id"))


def resumen():
    est = motor.estado() if motor.activo() else None
    if est is None:
        apto = _hay_licencia()
        return Resumen(False, "", False, False, "", "", "", [], licencias.equipos_permitidos(), apto, "" if apto else textos.SIN_LICENCIA)
    equipos = [EquipoVista(e.id.hex(), _id_corto(bytes(e.id)), e.nombre, e.desde, bytes(e.id) == bytes(est.equipo)) for e in _vigentes()]
    return Resumen(
        True,
        cifrado.huella_corta(est.seq, bytes(est.cabeza)),
        est.seq == est.seq_central and est.conectado,
        est.conectado,
        est.detenido,
        est.detalle,
        est.aviso,
        equipos,
        licencias.equipos_permitidos(),
        False,
        "",
    )


def encender(nombre, usuario, request):
    from .models import EntradaGuardada, Equipo, Estado, Llave

    _exigir_licencia()
    if motor.activo():
        raise ErrorEnlace(textos.YA_ENCENDIDO)
    nombre = _nombre_valido(nombre)
    equipo, negocio = llaves.equipo(crear=True), _negocio_de_licencia()
    recuperacion, llave_1 = sobre.nueva_clave(), cifrado.nueva_llave()
    instalacion = licencias.identidad()[0]
    pub_recuperacion = cifrado.recuperacion_publica(recuperacion)
    claro = _json({
        "equipos": [_equipo_json(equipo, nombre, instalacion)],
        "recuperacion_pub": pub_recuperacion.hex(),
        "sello_recuperacion": cifrado.sello_recuperacion(recuperacion, negocio, equipo.pub_firma).hex(),
        "version": version.actual(),
        "esquema": motor.esquema_local().hex(),
    })
    envolturas = {cifrado.ID_RECUPERACION: cifrado.envolver(llave_1, pub_recuperacion, cifrado.contexto_envoltura(negocio, 1, cifrado.ID_RECUPERACION))}
    genesis = cifrado.sellar_entrada(cifrado.GENESIS, negocio, 1, llave_1, 1, cifrado.PREVIO_INICIAL, equipo, motor.esquema_local(), claro, envolturas)
    cabeza = cifrado.huella(genesis)
    with transaction.atomic():
        sellada = cifrado.cifrar_foto(llave_1, negocio, 1, 1, cabeza, equipo, foto.tomar())
        _crear_en_central(genesis, sellada)
        Estado.objects.create(
            pk=1, negocio=negocio, equipo=equipo.id, seq=1, cabeza=cabeza, epoca=1, genesis=genesis, recuperacion_pub=pub_recuperacion,
            esquema_red=motor.esquema_local(), version_red=version.actual(),
        )
        Equipo.objects.create(id=equipo.id, pub_firma=equipo.pub_firma, pub_kem=equipo.pub_kem, nombre=nombre, instalacion=instalacion, desde=1)
        Llave.objects.create(epoca=1, llave=llave_1)
        EntradaGuardada.objects.create(seq=1, huella=cabeza, entrada=genesis)
    motor.refrescar()
    _registrar_aparte("enlace_encendido", usuario, request)
    return Hoja(sobre.clave_a_texto(recuperacion), str(uuid.UUID(bytes=negocio)), cifrado.huella_corta(1, cabeza), timezone.now())


def _crear_en_central(genesis, sellada):
    try:
        motor.central.crear(genesis, sellada)
    except RechazoCentral as error:
        raise ErrorEnlace(textos.YA_EXISTE) from error
    except SinRespuesta as error:
        raise ErrorEnlace(textos.SIN_CONEXION) from error


def _registrar_aparte(accion, usuario, request, datos=None):
    try:
        motor.escribir(lambda: registrar(accion, usuario=usuario, request=request, datos=datos))
    except ErrorEnlace:
        logger.exception("No se pudo anotar %s en la bitácora", accion)


def nuevo_codigo(request):
    _exigir_activo()
    tope = licencias.equipos_permitidos()
    if tope is not None and len(_vigentes()) >= tope:
        raise ErrorEnlace(textos.TOPE_ALCANZADO)
    codigo = cifrado.nuevo_codigo()
    try:
        vence = _de_central(lambda: motor.central.abrir_buzon(cifrado.buzon_de(codigo).hex()))
    except RechazoCentral as error:
        raise ErrorEnlace(textos.SIN_CONEXION) from error
    request.session[CLAVE_CODIGO] = {"codigo": codigo, "vence": vence.isoformat()}
    registrar("enlace_codigo_generado", request=request)
    return Codigo("-".join(codigo[i:i + 4] for i in range(0, len(codigo), 4)), vence)


def _codigo_de_la_sesion(request):
    ficha = request.session.get(CLAVE_CODIGO)
    if not ficha or datetime.fromisoformat(ficha["vence"]) <= timezone.now():
        request.session.pop(CLAVE_CODIGO, None)
        raise ErrorEnlace(textos.CODIGO_VENCIDO)
    return ficha["codigo"]


def _leer_solicitud(request, codigo):
    try:
        leida = _de_central(lambda: motor.central.leer_solicitud(cifrado.buzon_de(codigo).hex()))
    except RechazoCentral as error:
        request.session.pop(CLAVE_CODIGO, None)
        raise ErrorEnlace(textos.CODIGO_VENCIDO) from error
    if leida is None:
        raise TodaviaNo(textos.TODAVIA_NO_SOLICITUD)
    return leida


def _datos_del_nuevo(request, codigo, solicitud):
    try:
        return cifrado.verificar_solicitud(codigo, solicitud)
    except cifrado.ErrorEntrada as error:
        motor.central.cerrar_buzon(cifrado.buzon_de(codigo).hex())
        request.session.pop(CLAVE_CODIGO, None)
        raise ErrorEnlace(textos.CODIGO_NO_COINCIDE) from error


def _dar_de_alta(est, pub_firma, pub_kem, nombre, instalacion):
    from .models import Equipo

    identificador = cifrado.id_de(pub_firma)
    if Equipo.objects.filter(id=identificador).exists():
        return
    tope = licencias.equipos_permitidos()
    if tope is not None and len(_vigentes()) >= tope:
        raise ErrorEnlace(textos.TOPE_ALCANZADO)
    claro = _json({"equipo": {"id": identificador.hex(), "pub_firma": pub_firma.hex(), "pub_kem": pub_kem.hex(), "nombre": nombre[:LARGO_NOMBRE], "instalacion": instalacion}})
    motor.publicar_cambio(est, cifrado.ALTA, est.epoca, claro)


def _paquete_de_enlace(est):
    from .models import Equipo, Llave

    return {
        "negocio": bytes(est.negocio).hex(),
        "epoca": est.epoca,
        "llaves": {str(fila.epoca): bytes(fila.llave).hex() for fila in Llave.objects.all()},
        "seq": est.seq,
        "cabeza": bytes(est.cabeza).hex(),
        "genesis": bytes(est.genesis).hex(),
        "equipos": [
            {"id": bytes(e.id).hex(), "pub_firma": bytes(e.pub_firma).hex(), "pub_kem": bytes(e.pub_kem).hex(), "nombre": e.nombre, "instalacion": e.instalacion, "desde": e.desde, "hasta": e.hasta}
            for e in Equipo.objects.order_by("desde", "id")
        ],
        "aprobo": bytes(est.equipo).hex(),
        "recuperacion_pub": bytes(est.recuperacion_pub).hex(),
        "secretos": {nombre: getattr(settings, nombre.upper()).hex() for nombre in llaves.SECRETOS_COMPARTIDOS},
        "version": version.actual(),
        "esquema": motor.esquema_local().hex(),
    }


def aprobar(request, usuario):
    _exigir_activo()
    codigo = _codigo_de_la_sesion(request)
    solicitud, instalacion = _leer_solicitud(request, codigo)
    pub_firma, pub_kem, nombre = _datos_del_nuevo(request, codigo, solicitud)
    est = motor.estado()
    _dar_de_alta(est, pub_firma, pub_kem, nombre, instalacion)
    est = motor.estado()
    equipo = llaves.equipo()
    sellada = cifrado.cifrar_foto(motor.llave_de_epoca(est.epoca), bytes(est.negocio), est.epoca, est.seq, bytes(est.cabeza), equipo, foto.tomar())
    _de_central(lambda: motor.central.subir_foto(est.seq, sellada))
    respuesta = cifrado.respuesta_enlace(codigo, solicitud, _json(_paquete_de_enlace(est)))
    _responder(cifrado.buzon_de(codigo).hex(), respuesta)
    request.session.pop(CLAVE_CODIGO, None)
    registrar("enlace_equipo_agregado", usuario=usuario, request=request, datos={"nombre": nombre})
    return nombre


def _responder(buzon, respuesta):
    try:
        _de_central(lambda: motor.central.responder(buzon, respuesta))
    except RechazoCentral as error:
        raise ErrorEnlace(textos.TOPE_ALCANZADO if error.estado == 403 else textos.CODIGO_VENCIDO) from error


def pedir_union(request, codigo, nombre):
    from configuracion.models import Negocio

    _exigir_licencia()
    if motor.activo():
        raise ErrorEnlace(textos.YA_ENCENDIDO)
    negocio = Negocio.actual()
    if negocio is not None and negocio.configurado:
        raise ErrorEnlace(textos.YA_CONFIGURADA)
    try:
        codigo = cifrado.normalizar_codigo(codigo)
    except cifrado.ErrorEntrada as error:
        raise ErrorEnlace(textos.CODIGO_INVALIDO) from error
    nombre = _nombre_valido(nombre)
    solicitud = cifrado.solicitud_enlace(codigo, llaves.equipo(crear=True), nombre)
    try:
        _de_central(lambda: motor.central.solicitar(cifrado.buzon_de(codigo).hex(), solicitud))
    except RechazoCentral as error:
        raise ErrorEnlace({404: textos.CODIGO_INEXISTENTE, 409: textos.CODIGO_USADO}.get(error.estado, textos.SIN_LUGAR)) from error
    request.session[CLAVE_UNION] = {"codigo": codigo, "nombre": nombre}


def _paquete_de_la_respuesta(request):
    ficha = request.session.get(CLAVE_UNION)
    if not ficha:
        raise ErrorEnlace(textos.CODIGO_VENCIDO)
    codigo = ficha["codigo"]
    buzon = cifrado.buzon_de(codigo).hex()
    try:
        respuesta = _de_central(lambda: motor.central.respuesta(buzon))
    except RechazoCentral as error:
        request.session.pop(CLAVE_UNION, None)
        raise ErrorEnlace(textos.CODIGO_VENCIDO) from error
    if respuesta is None:
        raise TodaviaNo(textos.TODAVIA_NO_RESPUESTA)
    solicitud = cifrado.solicitud_enlace(codigo, llaves.equipo(), ficha["nombre"])
    try:
        return json.loads(cifrado.abrir_respuesta(codigo, solicitud, respuesta, llaves.equipo()))
    except (cifrado.ErrorEntrada, ValueError) as error:
        raise ErrorEnlace(textos.RESPUESTA_INVALIDA) from error


def _revisar_paquete(paquete):
    if paquete["version"] != version.actual() or paquete["esquema"] != motor.esquema_local().hex():
        raise ErrorEnlace(textos.VERSION_DISTINTA.format(v=paquete["version"]))
    if bytes.fromhex(paquete["negocio"]) != _negocio_de_licencia():
        raise ErrorEnlace(textos.RESPUESTA_INVALIDA)


def _foto_del_paquete(paquete):
    equipos = {bytes.fromhex(e["id"]): bytes.fromhex(e["pub_firma"]) for e in paquete["equipos"]}
    claves = {int(epoca): bytes.fromhex(llave) for epoca, llave in paquete["llaves"].items()}
    try:
        encontrada = motor.central.ultima_foto(paquete["seq"])
        if encontrada is None or encontrada[0] != paquete["seq"]:
            raise ErrorEnlace(textos.FOTO_FALTANTE)
        return cifrado.abrir_foto(encontrada[1], bytes.fromhex(paquete["negocio"]), lambda i, _: equipos.get(i), lambda e, _: claves.get(e), paquete["seq"], bytes.fromhex(paquete["cabeza"]))
    except SinRespuesta as error:
        raise ErrorEnlace(textos.SIN_CONEXION) from error
    except (RechazoCentral, cifrado.ErrorEntrada) as error:
        raise ErrorEnlace(textos.FOTO_FALTANTE) from error


def _filas_del_enlace(paquete):
    from .models import Equipo, Estado, Llave

    equipo = llaves.equipo()
    Estado.objects.create(
        pk=1, negocio=bytes.fromhex(paquete["negocio"]), equipo=equipo.id, seq=paquete["seq"], cabeza=bytes.fromhex(paquete["cabeza"]), epoca=paquete["epoca"],
        genesis=bytes.fromhex(paquete["genesis"]), recuperacion_pub=bytes.fromhex(paquete["recuperacion_pub"]),
        esquema_red=bytes.fromhex(paquete["esquema"]), version_red=paquete["version"], seq_central=paquete["seq"],
    )
    for epoca, llave in paquete["llaves"].items():
        Llave.objects.create(epoca=int(epoca), llave=bytes.fromhex(llave))
    for e in paquete["equipos"]:
        Equipo.objects.create(
            id=bytes.fromhex(e["id"]), pub_firma=bytes.fromhex(e["pub_firma"]), pub_kem=bytes.fromhex(e["pub_kem"]),
            nombre=e["nombre"], instalacion=e["instalacion"], desde=e["desde"], hasta=e["hasta"],
        )


def _aprobar_este_navegador(request):
    from cuentas.models import Dispositivo

    Dispositivo.objects.filter(pk=request.dispositivo.pk).update(estado=Dispositivo.APROBADO, nombre="Esta computadora", aprobado_en=timezone.now())


def completar_union(request):
    _exigir_licencia()
    paquete = _paquete_de_la_respuesta(request)
    try:
        _revisar_paquete(paquete)
        datos = _foto_del_paquete(paquete)
        secretos = {nombre: paquete["secretos"][nombre] for nombre in llaves.SECRETOS_COMPARTIDOS}
        nueva = bytes.fromhex(secretos["clave_secretos"])
    except (KeyError, TypeError, ValueError) as error:
        raise ErrorEnlace(textos.RESPUESTA_INVALIDA) from error
    vieja = bytes(settings.CLAVE_SECRETOS)
    foto.restaurar(datos)
    llaves.recifrar_locales(vieja, nueva)
    llaves.guardar_secretos(secretos)
    with transaction.atomic():
        _filas_del_enlace(paquete)
    motor.anclar_ultimo_evento()
    _aprobar_este_navegador(request)
    motor.refrescar()
    _alcanzar_sin_fallar()
    request.session.pop(CLAVE_UNION, None)


def _alcanzar_sin_fallar():
    try:
        motor.alcanzar()
    except (ErrorEnlace, cifrado.ErrorEntrada):
        logger.exception("Esta computadora quedó enlazada, pero todavía no pudo alcanzar los últimos cambios")


def _quitar_en_central(equipo):
    try:
        motor.central.quitar(equipo.instalacion)
    except RechazoCentral as error:
        if error.estado != 404:
            raise ErrorEnlace(textos.BAJA_SIN_AVISO) from error
    except SinRespuesta as error:
        raise ErrorEnlace(textos.BAJA_SIN_AVISO) from error


def _publicar_baja(est, quitada):
    negocio, epoca, nueva = bytes(est.negocio), est.epoca + 1, cifrado.nueva_llave()
    envolturas = {bytes(e.id): cifrado.envolver(nueva, bytes(e.pub_kem), cifrado.contexto_envoltura(negocio, epoca, bytes(e.id))) for e in _vigentes() if bytes(e.id) != quitada}
    envolturas[cifrado.ID_RECUPERACION] = cifrado.envolver(nueva, bytes(est.recuperacion_pub), cifrado.contexto_envoltura(negocio, epoca, cifrado.ID_RECUPERACION))
    motor.guardar_llave(epoca, nueva)
    motor.publicar_cambio(est, cifrado.BAJA, epoca, _json({"quita": quitada.hex()}), envolturas, llave=nueva)


def dar_de_baja(equipo_hex, usuario, request):
    from .models import Equipo

    _exigir_activo()
    try:
        quitada = bytes.fromhex(equipo_hex)
    except ValueError as error:
        raise ErrorEnlace(textos.BAJA_INEXISTENTE) from error
    est = motor.estado()
    if quitada == bytes(est.equipo):
        raise ErrorEnlace(textos.BAJA_PROPIA)
    fila = Equipo.objects.filter(id=quitada).first()
    if fila is None:
        raise ErrorEnlace(textos.BAJA_INEXISTENTE)
    if fila.hasta is None:
        _publicar_baja(est, quitada)
    _quitar_en_central(fila)
    registrar("enlace_equipo_quitado", usuario=usuario, request=request, datos={"nombre": fila.nombre})
    return fila.nombre
