from django.db import connection, transaction
from django.http import StreamingHttpResponse
from emision import ajustes
from emision import views as base
from mensajeria.views import _autenticar_servicio, _exigir, _servicio

from . import avisos, servicios, turnos

MEGA = 1024 * 1024
MAXIMO_ENTRADA = 16 * MEGA + 64 * 1024
MAXIMO_FOTO = 64 * MEGA
MAXIMO_CREAR = 4 + MAXIMO_ENTRADA + MAXIMO_FOTO
MAXIMO_ARCHIVO = 6 * MEGA
MAXIMO_SOLICITUD = 300
MAXIMO_RESPUESTA = 64 * 1024
MAXIMO_ENTRADAS_POR_PETICION = 500


def _limite_del_cuerpo(maximo):
    if maximo is None:
        return base.LIMITE_CUERPO
    return (maximo + 2) // 3 * 4 + base.LIMITE_CUERPO


def _comprobar_adjunto(adjunto, maximo):
    if not adjunto:
        raise base.Denegado(400, "adjunto_ausente")
    if len(adjunto) > maximo:
        raise base.Denegado(413, "adjunto_grande")


def _ruta(accion, maximo=None):
    def decorador(manejar):
        @_servicio(
            accion,
            con_adjunto=maximo is not None,
            limite=_limite_del_cuerpo(maximo),
        )
        def vista(instalacion, datos, *adjunto):
            for contenido in adjunto:
                _comprobar_adjunto(contenido, maximo)
            return manejar(instalacion, datos, *adjunto)

        return vista

    return decorador


def _de_admitida(accion, maximo=None):
    def decorador(manejar):
        @_ruta(accion, maximo)
        def vista(instalacion, datos, *adjunto):
            return manejar(servicios.admitido_de(instalacion), datos, *adjunto)

        return vista

    return decorador


@_ruta("enlace_crear", MAXIMO_CREAR)
def crear(instalacion, datos, adjunto):
    _exigir(datos, {})
    return servicios.crear(instalacion, adjunto)


@_de_admitida("enlace_anexar", MAXIMO_ENTRADA)
def anexar(admitido, datos, entrada):
    _exigir(datos, {}, {"turno": str})
    return servicios.anexar(admitido, entrada, datos.get("turno"))


def _limites_de_turno():
    limites = turnos.Limites(
        ajustes.valor("turno_plazo"),
        ajustes.valor("turno_espera"),
        ajustes.valor("turnos_maximo"),
        ajustes.valor("turnos_por_equipo"),
    )
    connection.close()
    return limites


@_de_admitida("enlace_turno")
def turno(admitido, datos):
    _exigir(datos, {"ficha": str})
    return servicios.pedir_turno(admitido, datos["ficha"], _limites_de_turno())


@_de_admitida("enlace_turno_soltar")
def turno_soltar(admitido, datos):
    _exigir(datos, {"turno": str})
    return servicios.soltar_turno(admitido, datos["turno"])


@_de_admitida("enlace_entradas")
def entradas(admitido, datos):
    _exigir(datos, {"desde": int, "limite": int})
    if datos["desde"] < 1 or not 1 <= datos["limite"] <= MAXIMO_ENTRADAS_POR_PETICION:
        raise base.Denegado(400, "rango_invalido")
    return servicios.entradas(admitido.enlace, datos["desde"], datos["limite"])


@_de_admitida("enlace_foto_subir", MAXIMO_FOTO)
def foto_subir(admitido, datos, foto):
    _exigir(datos, {"seq": int})
    return servicios.subir_foto(admitido.enlace, datos["seq"], foto)


@_de_admitida("enlace_foto")
def foto(admitido, datos):
    _exigir(datos, {"hasta": int})
    return servicios.ultima_foto(admitido.enlace, datos["hasta"])


@_de_admitida("enlace_archivo_subir", MAXIMO_ARCHIVO)
def archivo_subir(admitido, datos, sobre):
    _exigir(datos, {"id": str})
    return servicios.subir_archivo(admitido.enlace, datos["id"], sobre)


@_de_admitida("enlace_archivo")
def archivo(admitido, datos):
    _exigir(datos, {"id": str})
    return servicios.bajar_archivo(admitido.enlace, datos["id"])


@_de_admitida("enlace_buzon_abrir")
def buzon_abrir(admitido, datos):
    _exigir(datos, {"buzon": str})
    return servicios.abrir_buzon(admitido, datos["buzon"])


@_ruta("enlace_solicitar", MAXIMO_SOLICITUD)
def solicitar(instalacion, datos, solicitud):
    _exigir(datos, {"buzon": str})
    return servicios.solicitar(instalacion, datos["buzon"], solicitud)


@_de_admitida("enlace_buzon_leer")
def buzon_leer(admitido, datos):
    _exigir(datos, {"buzon": str})
    return servicios.leer_solicitud(admitido.enlace, datos["buzon"])


@_de_admitida("enlace_responder", MAXIMO_RESPUESTA)
def responder(admitido, datos, respuesta):
    _exigir(datos, {"buzon": str})
    return servicios.responder(admitido.enlace, datos["buzon"], respuesta)


@_ruta("enlace_respuesta")
def respuesta(instalacion, datos):
    _exigir(datos, {"buzon": str})
    return servicios.leer_respuesta(instalacion, datos["buzon"])


@_de_admitida("enlace_buzon_cerrar")
def buzon_cerrar(admitido, datos):
    _exigir(datos, {"buzon": str})
    return servicios.cerrar_buzon(admitido.enlace, datos["buzon"])


@_de_admitida("enlace_quitar")
def quitar(admitido, datos):
    _exigir(datos, {"instalacion": str})
    return servicios.quitar(admitido, datos["instalacion"])


def _conexion_de_avisos(cuerpo):
    instalacion, carga, tolerancia = _autenticar_servicio(cuerpo, "enlace_avisos")
    with transaction.atomic():
        base._gastar_sello(instalacion, carga, tolerancia)
    _exigir(carga["datos"], {})
    admitido = servicios.admitido_de(instalacion)
    conexion = avisos.abrir(
        admitido.enlace_id, instalacion.pk, ajustes.valor("avisos_maximo")
    )
    return conexion, admitido.enlace.cabeza_seq


def _corriente_de_avisos(conexion, cabeza):
    connection.close()
    respuesta = StreamingHttpResponse(
        avisos.flujo(conexion, cabeza), content_type="text/event-stream"
    )
    respuesta["Cache-Control"] = "no-store"
    respuesta["X-Accel-Buffering"] = "no"
    return respuesta


def avisos_de_enlace(request):
    if request.method != "POST":
        return base._negar(405)
    if base._demasiados_rechazos(request):
        return base._negar(429)
    try:
        cuerpo = base._campos(request, base.CAMPOS_RENOVAR, base.LIMITE_CUERPO, ())
        conexion, cabeza = _conexion_de_avisos(cuerpo)
    except base.Denegado as error:
        base._anotar_rechazo(request, error)
        return base._negar(error.estado)
    if conexion is None:
        return base._responder({"error": "ocupado"}, 503)
    return _corriente_de_avisos(conexion, cabeza)
