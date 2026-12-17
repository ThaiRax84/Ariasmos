"""Una computadora del negocio en su propio proceso. Lee órdenes JSON por stdin, responde por stdout."""
import json
import os
import sys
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
INSTALACION = cifrado.Equipo(SEMILLA).id.hex() * 2


class Sesion(dict):
    modified = False


PETICION = types.SimpleNamespace(session=Sesion(), META={}, user=None, dispositivo=None)
conflictos = [0]


def preparar():
    os.makedirs(CARPETA, exist_ok=True)
    if not os.path.exists(os.path.join(CARPETA, "configuracion.json")):
        with open(os.path.join(CARPETA, "configuracion.json"), "w", encoding="utf-8") as archivo:
            json.dump({"semilla_enlace": SEMILLA.hex()}, archivo)
    licencias = servicios.licencias
    licencias.situacion = lambda: types.SimpleNamespace(estado="vigente")
    licencias.servicios_disponibles = lambda: True
    licencias.negocio_de_licencia = lambda: str(uuid.UUID(NEGOCIO)) if NEGOCIO else None
    licencias.identidad = lambda: (INSTALACION, None)
    licencias.equipos_permitidos = lambda: None
    servicios._aprobar_este_navegador = lambda request: None
    central = CentralSimulada(os.environ["CENTRAL"], INSTALACION)
    anexar = central.anexar

    def contando(entrada):
        respuesta = anexar(entrada)
        conflictos[0] += respuesta["estado"] == "base_vieja"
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
        titular = Titular.objects.get(nombre=nombre)
        return libro.registrar_pago(titular, importe, Pago.EFECTIVO, op, turno=turno_abierto(op), piezas=cobro_en_piezas(importe)).pk

    return escribiendo(hacer)


def volcado():
    cruda = connection.cursor().connection
    tablas = [t for (t,) in cruda.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name") if not motor.es_local(t)]
    return {"filas": {t: [repr(f) for f in cruda.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t in tablas}}


def estado():
    est = motor.estado()
    return {
        "seq": est.seq, "cabeza": bytes(est.cabeza).hex(), "epoca": est.epoca, "pendiente": est.pendiente is not None,
        "corta": cifrado.huella_corta(est.seq, bytes(est.cabeza)), "conflictos": conflictos[0], "detenido": est.detenido,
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
