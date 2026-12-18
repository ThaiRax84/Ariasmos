import traceback

from django.utils import timezone

from actualizaciones import servicios as actualizaciones
from auditoria.servicios import registrar, verificar_cadena
from banco import carpeta as carpeta_banco
from banco.models import depurar_cargas
from cobros import generacion
from cortes import servicios as cortes
from cuentas import secretos
from enlace import avisos, motor as enlace_motor, textos
from licencias import servicios as licencias
from respaldos import servicios as respaldos
from cuentas.servicios import depurar_pendientes
from solicitudes import motor

from .models import Tarea, hoy_negocio


def _cargos(hoy):
    return f"{generacion.generar_recurrentes(hoy)} cargos recurrentes"


def _recargos(hoy):
    return f"{generacion.generar_recargos(hoy)} recargos"


def _solicitudes(hoy):
    motor.caducar_vencidas()
    return "solicitudes vencidas caducadas"


def _equipos(hoy):
    return f"{depurar_pendientes()} equipos pendientes depurados"


def _cargas(hoy):
    return f"{depurar_cargas()} archivos en revisión vencidos depurados"


def _secretos(hoy):
    cambiados = secretos.cifrar_pendientes()
    if secretos.en_claro():
        raise RuntimeError("quedan secretos del autenticador en claro")
    return f"{cambiados} secretos del autenticador cifrados"


def _carpeta_banco(hoy):
    informe = carpeta_banco.revisar()
    if informe.get("sin_carpeta"):
        return "sin carpeta vigilada del banco"
    if informe.get("bloqueada"):
        raise RuntimeError(f"carpeta vigilada del banco detenida: {informe['bloqueada']}")
    return f"{informe['importados']} importados, {informe['rechazados']} rechazados y {informe['esperando']} en espera en la carpeta del banco"


def _mayores(hoy):
    return f"{len(cortes.generar_mayores(hoy))} cortes mayores generados"


def _vencidos(hoy):
    return f"{len(cortes.cerrar_vencidos(hoy))} cortes mayores cerrados sin revisar"


def _cobranza(hoy):
    return "lista de cobranza generada" if cortes.cobranza_programada(hoy) else "sin lista de cobranza hoy"


def _entregas(hoy):
    hechas, fallidas = cortes.ejecutar_entregas()
    if fallidas:
        raise RuntimeError(f"{fallidas} entregas fallaron y se reintentarán ({hechas} entregadas)")
    return f"{hechas} entregas hechas"


def _respaldo(hoy):
    if not respaldos.carpeta():
        return "sin carpeta de respaldo configurada"
    if not respaldos.toca_respaldo():
        return "todavía no toca respaldo"
    registro = respaldos.respaldar(automatico=True, dia=hoy)
    if registro is None:
        return "otro trabajador ya hizo el respaldo de hoy"
    if registro.resultado != registro.CORRECTO:
        raise RuntimeError(f"respaldo fallido: {registro.mensaje}")
    return f"respaldo {registro.archivo}"


def _prueba(hoy):
    if not respaldos.toca_prueba():
        return "todavía no toca prueba de restauración"
    registro = respaldos.probar(automatico=True, dia=hoy)
    if registro is None:
        return "otro trabajador ya hizo la prueba de hoy"
    if registro.resultado != registro.CORRECTO:
        raise RuntimeError(f"prueba de restauración fallida: {registro.mensaje}")
    return f"prueba de restauración correcta de {registro.archivo}"


def _bitacora(hoy):
    resultado = verificar_cadena(guardar=True)
    if not resultado.valida:
        raise RuntimeError(f"bitácora no íntegra: {resultado.motivo} en el evento {resultado.numero}")
    return f"bitácora íntegra ({resultado.total} eventos)"


def _actualizaciones(hoy):
    return actualizaciones.ciclo(en_hilo=True)


TAREAS = (
    ("generar_cargos", _cargos, False),
    ("generar_recargos", _recargos, False),
    ("caducar_solicitudes", _solicitudes, False),
    ("depurar_equipos", _equipos, False),
    ("depurar_cargas", _cargas, False),
    ("carpeta_banco", _carpeta_banco, False),
    ("cifrar_secretos", _secretos, False),
    ("generar_cortes_mayores", _mayores, False),
    ("cerrar_cortes_vencidos", _vencidos, False),
    ("lista_cobranza", _cobranza, False),
    ("entregar_cortes", _entregas, False),
    ("respaldo", _respaldo, False),
    ("prueba_respaldo", _prueba, False),
    ("verificar_bitacora", _bitacora, True),
    ("actualizaciones", _actualizaciones, False),
    ("licencia", licencias.tarea_renovar, False),
)

ESCRIBEN_DATOS = frozenset(
    {"generar_cargos", "generar_recargos", "carpeta_banco", "generar_cortes_mayores", "cerrar_cortes_vencidos", "entregar_cortes", "caducar_solicitudes"}
)


def _motivo_de_omision():
    if not enlace_motor.activo():
        return None
    if enlace_motor.estado_actual().detenido:
        return textos.OMITIDA_DETENIDA
    return None if avisos.asegurar() else textos.OMITIDA_SIN_CENTRAL


def _anotar(tarea, hoy, exito, texto):
    sin_cambios = (tarea.exito, tarea.ultima_fecha, tarea.resultado) == (exito, hoy, texto)
    if enlace_motor.activo() and sin_cambios:
        return
    Tarea.objects.filter(pk=tarea.pk).update(ultima_ejecucion=timezone.now(), ultima_fecha=hoy, exito=exito, resultado=texto, ejecuciones=tarea.ejecuciones + 1)


def _ejecutar(nombre, funcion, diaria, hoy):
    tarea, _ = Tarea.objects.get_or_create(nombre=nombre)
    if diaria and tarea.exito and tarea.ultima_fecha is not None and tarea.ultima_fecha >= hoy:
        return nombre, True, "ya se hizo hoy"
    try:
        texto = funcion(hoy)
        exito = True
    except Exception as error:
        texto = f"{type(error).__name__}: {error}"[:500]
        exito = False
        registrar("tarea_fallida", datos={"tarea": nombre, "error": texto, "detalle": traceback.format_exc()[-1500:]})
    _anotar(tarea, hoy, exito, texto)
    return nombre, exito, texto


def _correr(nombre, funcion, diaria, hoy):
    try:
        return enlace_motor.tarea(_ejecutar, nombre, funcion, diaria, hoy)
    except enlace_motor.ErrorEnlace as error:
        return nombre, False, error.mensaje


def ejecutar_ciclo(hoy=None):
    hoy = hoy or hoy_negocio()
    omision = _motivo_de_omision()
    if omision:
        return [(nombre, True, omision) for nombre, _, _ in TAREAS]
    informe = []
    escribe = licencias.permite_escribir()
    for nombre, funcion, diaria in TAREAS:
        if nombre in ESCRIBEN_DATOS and not escribe:
            informe.append((nombre, True, "omitida: la licencia está en solo consulta"))
        elif nombre == "carpeta_banco" and enlace_motor.activo():
            informe.append((nombre, True, textos.OMITIDA_CARPETA))
        else:
            informe.append(_correr(nombre, funcion, diaria, hoy))
    return informe
