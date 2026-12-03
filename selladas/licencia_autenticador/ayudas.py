import hashlib
import re
import uuid
from datetime import timedelta

from cryptography.hazmat.primitives import serialization
from django.apps import apps
from django.contrib.sessions.models import Session
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from nucleo import totp
from pruebas.conftest import CONTRASENA, codigo_actual

# Supuestos del contrato 21 que no fija un nombre: se cambian aquí si el producto usa otro.
COOKIE = "ariasmos_recordado"
CASILLA = "recordar"
PARAMETRO = "autenticador_recordar_dias"
CODIGO_ACTIVACION = "7QK2M-9XKDH-4PRWT-NB3ZC"  # inventado, con la forma de Central (20 caracteres)
OLVIDAR_TODOS = "olvidar_equipos"  # botón de Configuración · Seguridad (el contrato no da nombre de ruta)
OLVIDAR_MIOS = "olvidar_mis_equipos"  # botón en la cuenta de cada usuario (el contrato no da nombre de ruta)


def crudos(privada):
    return privada.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def formas_del_codigo(codigo=CODIGO_ACTIVACION):
    return {codigo, codigo.replace("-", ""), codigo.lower(), codigo.replace("-", "").lower()}


def documento_licencia(privada, huella_instalacion, dias=365):
    from licencias import reloj
    from nucleo.licencia import firmar, texto_de

    emitida = reloj.ahora().replace(microsecond=0) - timedelta(minutes=1)
    carga = {
        "formato": 1,
        "producto": "ariasmos",
        "tipo": "licencia",
        "negocio": str(uuid.uuid4()),
        "instalacion": huella_instalacion,
        "plan": "base",
        "modulos": [],
        "serie": 1,
        "emitida": texto_de(emitida),
        "vence": texto_de(emitida + timedelta(days=dias)),
        "dias_gracia": 14,
    }
    return firmar(carga, privada)


class CentralDoble:
    """Sustituye licencias.cliente.enviar: responde lo que pida la prueba y anota cada código recibido."""

    def __init__(self, privada, resultado):
        self.privada = privada
        self.resultado = resultado
        self.codigos = []

    def __call__(self, ruta, cuerpo):
        from licencias import cliente, servicios

        self.codigos.append(cuerpo.get("codigo"))
        if self.resultado == "sin_conexion":
            raise cliente.SinConexion()
        if self.resultado == "rechazada":
            return 403, {}
        if self.resultado == "pago_pendiente":
            return 200, {"resultado": "pago_pendiente"}
        documento = documento_licencia(self.privada, servicios.instalacion().huella)
        return 200, {"resultado": "activada", "documento": documento}


def poner_central(monkeypatch, privada, resultado="activada"):
    from licencias import cliente

    doble = CentralDoble(privada, resultado)
    monkeypatch.setattr(cliente, "enviar", doble)
    return doble


def equipo_recordado():
    return apps.get_model("cuentas", "EquipoRecordado")


def poner_dias(dias):
    from configuracion.models import Parametro

    Parametro.objects.update_or_create(clave=PARAMETRO, defaults={"valor": str(dias)})


def casillas(html):
    formulario = re.search(r"<form\b[^>]*method=\"post\".*?</form>", html, re.S | re.I)
    texto = formulario.group(0) if formulario else html
    nombres = []
    for etiqueta in re.findall(r"<input\b[^>]*>", texto, re.I):
        if re.search(r"type=\"checkbox\"", etiqueta, re.I):
            nombre = re.search(r"name=\"([^\"]+)\"", etiqueta)
            if nombre:
                nombres.append(nombre.group(1))
    return nombres


def sesion_abierta(c):
    return "_auth_user_id" in c.session


def entrar(c, usuario, contrasena=CONTRASENA, **extra):
    return c.post(reverse("entrar"), {"usuario": usuario.usuario, "contrasena": contrasena, **extra})


def pidio_codigo(respuesta, c):
    return respuesta.status_code == 302 and respuesta.url == reverse("entrar_codigo") and not sesion_abierta(c)


def entro_sin_codigo(respuesta, c):
    return respuesta.status_code == 302 and respuesta.url != reverse("entrar_codigo") and sesion_abierta(c)


def salir(c):
    c.post(reverse("salir"))
    assert not sesion_abierta(c)


def codigo_incorrecto(usuario):
    validos = {codigo_actual(usuario, d) for d in (-2, -1, 0, 1, 2)}
    return next(f"{n:06d}" for n in range(123456, 999999, 111) if f"{n:06d}" not in validos)


def recordar_equipo(c, usuario, desfase=0, **post):
    """Contraseña + código con la casilla marcada; deja la sesión cerrada y devuelve el valor de la cookie."""
    assert pidio_codigo(entrar(c, usuario), c)
    pagina = c.get(reverse("entrar_codigo")).content.decode()
    nombres = casillas(pagina)
    assert nombres, "entrar_codigo no muestra la casilla «No pedirlo en este equipo por N días»"
    respuesta = c.post(reverse("entrar_codigo"), {"codigo": codigo_actual(usuario, desfase), nombres[0]: "on"}, **post)
    assert respuesta.status_code == 302 and sesion_abierta(c), "El código correcto con la casilla no abrió sesión"
    assert COOKIE in respuesta.cookies and respuesta.cookies[COOKIE].value, "Al recordar el equipo no se puso la cookie"
    valor = respuesta.cookies[COOKIE].value
    salir(c)
    c.cookies[COOKIE] = valor
    return valor, respuesta


def recordado_funciona(c, usuario):
    """Control positivo: la cookie recién creada sí salta el código (si no, la prueba no demostraría nada)."""
    respuesta = entrar(c, usuario)
    assert entro_sin_codigo(respuesta, c), "Con la cookie recién creada el equipo recordado no entró sin código"
    salir(c)


def sha256(valor):
    return hashlib.sha256(valor.encode()).hexdigest()


def filas_de_todas_las_tablas(excepto=()):
    contenido = {}
    with connection.cursor() as cursor:
        for tabla in connection.introspection.table_names(cursor):
            if any(tabla.startswith(prefijo) for prefijo in excepto):
                continue
            cursor.execute(f'SELECT * FROM "{tabla}"')
            contenido[tabla] = sorted(repr(fila) for fila in cursor.fetchall())
    return contenido


def sesiones_decodificadas():
    return [repr(s.get_decoded()) for s in Session.objects.all()]


def envejecer_reingreso(c, minutos=60):
    sesion = c.session
    sesion["reingreso_en"] = (timezone.now() - timedelta(minutes=minutos)).timestamp()
    sesion.save()


def otro_secreto(usuario):
    from cuentas import secretos

    secretos.guardar(usuario, totp.generar_secreto())
    usuario.totp_confirmado = True
    usuario.save()
