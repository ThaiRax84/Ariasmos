"""Una computadora del negocio en su propio proceso. Lee órdenes JSON por stdin, responde por stdout."""
import dataclasses
import hashlib
import json
import os
import sys
import threading
import time
import traceback
import types
import uuid

RAIZ = os.environ["ARIES_REPO"]
sys.path[:0] = [RAIZ, os.path.join(RAIZ, "sistema")]
os.environ["DJANGO_SETTINGS_MODULE"] = "pruebas.enlace.ajustes_nodo"

import django

django.setup()

from django.core.management import call_command
from django.db import connection, transaction
from enlace import foto, llaves, motor, recuperacion, servicios

from nucleo import cifrado_enlace as cifrado
from nucleo import sobre
from pruebas.enlace.central_simulada import CentralSimulada

CARPETA = os.environ["NODO_CARPETA"]
BASE = os.path.join(CARPETA, "cobro.sqlite3")
SEMILLA = bytes.fromhex(os.environ["SEMILLA"])
NEGOCIO = os.environ.get("NEGOCIO", "")
CENTRAL_REAL = os.environ.get("CENTRAL_REAL", "")
RETRASO = float(os.environ.get("RETRASO", "0"))
INSTALACION = cifrado.Equipo(SEMILLA).id.hex() * 2


class Sesion(dict):
    modified = False


PETICION = types.SimpleNamespace(session=Sesion(), META={}, user=None, dispositivo=None)
conflictos = [0]
ejecuciones = [0]
candado_de_cuenta = threading.Lock()


def _con_dobles():
    licencias = servicios.licencias
    licencias.situacion = lambda: types.SimpleNamespace(estado="vigente")
    licencias.servicios_disponibles = lambda: True
    licencias.negocio_de_licencia = lambda: str(uuid.UUID(NEGOCIO)) if NEGOCIO else None
    licencias.identidad = lambda: (INSTALACION, None)
    licencias.equipos_permitidos = lambda: None
    return CentralSimulada(os.environ["CENTRAL"], INSTALACION, plazo=float(os.environ.get("TURNO_PLAZO", "5")))


def _con_central_real():
    from django.conf import settings
    from licencias import cliente

    settings.CLAVE_SECRETOS = hashlib.sha256(b"clave-de-secretos" + SEMILLA).digest()
    settings.CENTRAL_URL = f"https://{CENTRAL_REAL}"
    settings.FABRICA = {"licencias": [os.environ["LLAVE_PUBLICA"]]}
    cliente._direccion = lambda ruta: f"http://{CENTRAL_REAL}{ruta}"
    return motor.central


def preparar():
    os.makedirs(CARPETA, exist_ok=True)
    if not os.path.exists(os.path.join(CARPETA, "configuracion.json")):
        with open(os.path.join(CARPETA, "configuracion.json"), "w", encoding="utf-8") as archivo:
            json.dump({"semilla_enlace": SEMILLA.hex(), "token_asistente_hash": django.conf.settings.TOKEN_ASISTENTE_HASH}, archivo)
    servicios._aprobar_este_navegador = lambda request: None
    central = _con_central_real() if CENTRAL_REAL else _con_dobles()
    anexar = central.anexar

    def contando(entrada, turno=None):
        respuesta = anexar(entrada, turno=turno)
        conflictos[0] += respuesta["estado"] in ("base_vieja", "en_turno")
        return respuesta

    central.anexar = contando
    motor.central = central
    call_command("migrate", verbosity=0)


def personas():
    from cuentas.models import Usuario

    return Usuario.objects.get(usuario="operacion"), Usuario.objects.get(usuario="supervision")


def sembrar():
    from pruebas.conftest import configurar, nuevo_usuario
    from pruebas.libro_ayudas import preparar_conceptos, turno_surtido

    roles = configurar()
    op = nuevo_usuario("operacion", roles["Operación"])
    nuevo_usuario("supervision", roles["Supervisión"])
    preparar_conceptos()
    turno_surtido(op)


def escribiendo(funcion):
    return motor.escribir(funcion)


def alta(nombre):
    from pruebas.libro_ayudas import titular_activo

    op, sup = personas()
    return escribiendo(lambda: titular_activo(op, sup, nombre).matricula)


def cobro(nombre, importe):
    from caja.servicios import turno_abierto
    from cobros import libro
    from cobros.models import Pago
    from titulares.models import Titular

    from pruebas.libro_ayudas import cobro_en_piezas

    op, _ = personas()

    def hacer():
        with candado_de_cuenta:
            ejecuciones[0] += 1
        titular = Titular.objects.get(nombre=nombre)
        time.sleep(RETRASO)
        return libro.registrar_pago(titular, importe, Pago.EFECTIVO, op, turno=turno_abierto(op), piezas=cobro_en_piezas(importe)).pk

    return escribiendo(hacer)


def parametro_si_falta(orden):
    from configuracion.models import Parametro

    def hacer():
        with candado_de_cuenta:
            ejecuciones[0] += 1
        if not Parametro.objects.filter(clave=orden["clave"]).exists():
            Parametro.objects.create(clave=orden["clave"], valor="1")

    escribiendo(hacer)
    return ejecuciones[0]


def cobros_en_hilos(orden):
    errores = []

    def cobrar():
        try:
            for _ in range(orden["veces"]):
                cobro(orden["nombre"], orden["importe"])
        except Exception as error:
            errores.append(type(error).__name__)
        finally:
            connection.close()

    hilos = [threading.Thread(target=cobrar) for _ in range(orden["hilos"])]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    return errores


def volcado():
    cruda = connection.cursor().connection
    tablas = [t for (t,) in cruda.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name") if not motor.es_local(t)]
    return {"filas": {t: [repr(f) for f in cruda.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t in tablas}}


def estado():
    est = motor.estado()
    return {
        "seq": est.seq, "cabeza": bytes(est.cabeza).hex(), "epoca": est.epoca, "pendiente": est.pendiente is not None,
        "corta": cifrado.huella_corta(est.seq, bytes(est.cabeza)), "conflictos": conflictos[0], "ejecuciones": ejecuciones[0], "detenido": est.detenido,
    }


def subir_foto():
    est = motor.estado()
    sellada = cifrado.cifrar_foto(motor.llave_de_epoca(est.epoca), bytes(est.negocio), est.epoca, est.seq, bytes(est.cabeza), llaves.equipo(), foto.tomar())
    motor.central.subir_foto(est.seq, sellada)
    return len(sellada)


def recuperar(negocio, llave):
    datos_foto, datos, seq, _ = recuperacion.recuperar(motor.central, negocio, llave)
    foto.restaurar(datos_foto)
    with transaction.atomic(), connection.cursor() as cursor:
        for claro in datos:
            motor.reproducir(cursor, motor.desempaquetar_sentencias(claro))
    return {"seq": seq, "entradas_aplicadas": len(datos)}


CLIENTES = {}
ORIGINALES = {}


def _cliente_web(nombre):
    from django.test import Client

    from pruebas.conftest import cliente

    if nombre not in CLIENTES:
        if nombre == "nuevo":
            CLIENTES[nombre] = Client(raise_request_exception=False)
        else:
            from cuentas.models import Rol, Usuario

            usuario = Usuario.objects.filter(usuario=nombre).first() or _crear_usuario(nombre, Rol.objects.get(nombre=ROLES_WEB[nombre]))
            CLIENTES[nombre] = motor.tarea(cliente, usuario)
            CLIENTES[nombre].raise_request_exception = False
    return CLIENTES[nombre]


ROLES_WEB = {"direccion": "Dirección", "operacion": "Operación"}


def _crear_usuario(nombre, rol):
    from pruebas.conftest import nuevo_usuario

    return escribiendo(lambda: nuevo_usuario(nombre, rol))


def web(orden):
    from django.urls import reverse

    c = _cliente_web(orden.get("cliente", "operacion"))
    url = reverse(orden["ruta"], args=orden.get("args", ()))
    respuesta = getattr(c, orden.get("metodo", "get"))(url, orden.get("datos"))
    return {"estado": respuesta.status_code, "url": getattr(respuesta, "url", ""), "cuerpo": respuesta.content.decode(errors="replace"), "cache": respuesta.headers.get("Cache-Control", "")}


def post_cobro(orden):
    import re

    from django.urls import reverse
    from titulares.models import Titular

    from pruebas.libro_ayudas import campos_piezas

    c = _cliente_web("operacion")
    url = reverse("cobros:cobrar", args=[Titular.objects.get(nombre=orden["nombre"]).pk])
    previa = c.post(url, {"importe": str(orden["importe"])}).content.decode()
    ficha, centavos = (re.search(rf'name="{campo}" value="([^"]+)"', previa).group(1) for campo in ("ficha", "importe"))
    respuesta = c.post(url, {"paso": "confirmar", "ficha": ficha, "importe": centavos, **campos_piezas(int(centavos), "r_")})
    return {"estado": respuesta.status_code, "url": getattr(respuesta, "url", "")}


def recibo_pdf(_):
    from cobros.models import Recibo
    from django.urls import reverse

    respuesta = _cliente_web("operacion").get(reverse("cobros:recibo_pdf", args=[Recibo.objects.order_by("-pk").first().pk]))
    return {"estado": respuesta.status_code, "cuerpo": respuesta.content.decode(errors="replace")}


def cortar_siempre(orden):
    from enlace.central import SinRespuesta

    def sin_red(*_, **__):
        raise SinRespuesta("Sin red.")

    for metodo in ("anexar", "entradas"):
        ORIGINALES.setdefault(metodo, getattr(motor.central, metodo))
        setattr(motor.central, metodo, sin_red if orden["cortar"] else ORIGINALES[metodo])
    return True


def marcar_conectado(_):
    from enlace.models import Estado

    Estado.objects.filter(pk=1).update(conectado=True)
    return True


def ciclo(_):
    from configuracion import trabajador

    return [[nombre, exito, texto] for nombre, exito, texto in trabajador.ejecutar_ciclo()]


def crear_parametro(orden):
    from configuracion.models import Parametro

    return Parametro.objects.create(clave=orden["clave"], valor="1").pk


def ancla(_):
    from auditoria import ancla as ancla_auditoria
    from auditoria.models import Evento

    ultimo = Evento.objects.order_by("-numero").first()
    guardada = ancla_auditoria.leer() or {}
    return {"ancla": guardada.get("numero"), "autentica": ancla_auditoria.es_autentica(guardada), "ultimo": ultimo.numero}


def anuncio(orden):
    def publicar():
        est = motor.estado()
        claro = json.dumps({"version": orden["version"], "esquema": "ab" * 8}).encode()
        motor.publicar_entrada(est, cifrado.CONTROL, est.epoca, claro)

    return escribiendo(publicar)


def sembrar_solo(_):
    sembrar()
    return True


def identidad(_):
    from django.conf import settings

    return {"huella": servicios.licencias.identidad()[0], "clave": bytes(settings.CLAVE_SECRETOS).hex()}


def esperar_seq(orden):
    limite = time.monotonic() + orden["segundos"]
    while time.monotonic() < limite:
        est = motor.estado()
        if est.seq >= orden["seq"] or est.detenido:
            break
        time.sleep(0.05)
    return estado()


def subir_archivo(orden):
    from caja import comprobantes

    return escribiendo(lambda: comprobantes.guardar(comprobantes.ComprobanteRetiro.PNG, bytes.fromhex(orden["contenido"]))[0])


def leer_archivo(orden):
    from caja import comprobantes

    return comprobantes.ruta_de(orden["nombre"]).read_bytes().hex()


def pedir_a_central(orden):
    from enlace.central import RechazoCentral

    try:
        return {"entradas": len(motor.central.entradas(orden["desde"]))}
    except RechazoCentral as error:
        return {"rechazo": error.estado}


def resumen(_):
    return dataclasses.asdict(servicios.resumen())


def iniciar_avisos(_):
    from enlace import avisos

    return avisos.iniciar()


ORDENES_EXTRA = {
    "activar": lambda orden: servicios.licencias.activar(orden["codigo"]),
    "renovar": lambda _: servicios.licencias.renovar(),
    "avisos": iniciar_avisos,
    "esperar_seq": esperar_seq,
    "archivo_subir": subir_archivo,
    "archivo_leer": leer_archivo,
    "central": pedir_a_central,
    "resumen": resumen,
    "web": web,
    "post_cobro": post_cobro,
    "recibo_pdf": recibo_pdf,
    "cortar_siempre": cortar_siempre,
    "marcar_conectado": marcar_conectado,
    "ciclo": ciclo,
    "parametro": crear_parametro,
    "ancla": ancla,
    "anuncio": anuncio,
    "cobros_en_hilos": cobros_en_hilos,
    "parametro_si_falta": parametro_si_falta,
    "sembrar": sembrar_solo,
    "identidad": identidad,
    "token": lambda _: __import__("django.conf", fromlist=["settings"]).settings.TOKEN_ASISTENTE,
}


def ejecutar(orden):
    tipo = orden["orden"]
    if tipo == "iniciar":
        sembrar()
        hoja = servicios.encender("Computadora A", None, PETICION)
        return {"recuperacion": sobre.texto_a_clave(hoja.clave_texto).hex(), "estado": estado()}
    if tipo == "id":
        return llaves.equipo().id.hex()
    if tipo == "nuevo_codigo":
        return escribiendo(lambda: servicios.nuevo_codigo(PETICION)).texto.replace("-", "")
    if tipo == "pedir_union":
        return escribiendo(lambda: servicios.pedir_union(PETICION, orden["codigo"], orden["nombre"]))
    if tipo == "aprobar":
        return escribiendo(lambda: servicios.aprobar(PETICION, None))
    if tipo == "completar_union":
        servicios.completar_union(PETICION)
        return estado()
    if tipo == "alta":
        return alta(orden["nombre"])
    if tipo == "cobro":
        return cobro(orden["nombre"], orden["importe"])
    if tipo == "alcanzar":
        return motor.alcanzar()
    if tipo == "cortar":
        setattr(motor.central, "cortar_tras_aceptar" if orden["despues"] else "cortar_antes", True)
        return True
    if tipo == "resolver":
        return motor.resolver_pendiente()
    if tipo == "baja":
        return escribiendo(lambda: servicios.dar_de_baja(orden["equipo"], None, PETICION))
    if tipo == "volcado":
        return volcado()
    if tipo == "estado":
        return estado()
    if tipo == "foto":
        return subir_foto()
    if tipo == "recuperar":
        return recuperar(bytes.fromhex(orden["negocio"]), bytes.fromhex(orden["recuperacion"]))
    if tipo in ORDENES_EXTRA:
        return ORDENES_EXTRA[tipo](orden)
    if tipo == "esperar":
        time.sleep(orden["segundos"])
        return True
    raise ValueError(tipo)


preparar()
for linea in sys.stdin:
    try:
        respuesta = {"ok": True, "valor": ejecutar(json.loads(linea))}
    except Exception as error:
        respuesta = {"ok": False, "error": type(error).__name__, "mensaje": str(error)[:300], "traza": traceback.format_exc()[-1500:]}
    sys.stdout.write(json.dumps(respuesta) + "\n")
    sys.stdout.flush()
