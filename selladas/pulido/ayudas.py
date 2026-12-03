"""Ayudas comunes de las selladas de la fase 22 (pulido).

Supuestos que el contrato no fija con nombre (se cambian aquí si el producto usa otro):
- El script del bloqueo de envío es `js/sistema.js` (hoy define `prepararEnvioUnico`).
- Un formulario POST «lleva lo que el bloqueo necesita» si tiene un botón de envío (button submit, button sin tipo o input submit).
"""
import re
from html.parser import HTMLParser

from django.conf import settings
from django.db import connection
from django.test import Client
from django.urls import reverse

from nucleo import totp
from pruebas.conftest import CONTRASENA
from pruebas.test_asistente import paso_inicio, secreto_del_asistente
from pruebas.test_fabrica import Campos

TOKEN = settings.TOKEN_ASISTENTE
PLANTILLAS = ("academia", "escuela", "generico", "gimnasio", "rentas", "servicios")
CLABE_DATOS = {"clabe": "002 010 07777777777 1", "beneficiario": "Negocio Ficticio SA", "referencia_en": "ambos", "contacto_dudas": "55 1234 5678"}
SCRIPT_BLOQUEO = "js/sistema.js"


def sin_5xx(*respuestas):
    for respuesta in respuestas:
        assert respuesta.status_code < 500, respuesta.status_code


def formularios(html):
    lector = Campos(None)
    lector.feed(html)
    return lector.formularios


def formulario(respuesta, con):
    """Valores ya puestos del formulario POST que contiene el campo `con` (sin el token CSRF)."""
    sin_5xx(respuesta)
    for candidato in formularios(respuesta.content.decode()):
        if con in candidato["nombres"]:
            return {k: v for k, v in candidato["datos"].items() if k != "csrfmiddlewaretoken"}
    raise AssertionError(f"No hay formulario con {con}")


def sin_prefijos(datos, *prefijos):
    return {k: v for k, v in datos.items() if not any(re.fullmatch(re.escape(p) + r"\d+", k) for p in prefijos)}


def pide_piezas(respuesta, prefijo):
    sin_5xx(respuesta)
    texto = respuesta.content.decode()
    assert re.search(r'name="' + re.escape(prefijo) + r'\d+"', texto), f"La pantalla no pide piezas {prefijo}"
    return texto


def recorrer_asistente(plantilla, al_ver=None, con_pago=True):
    """Instalación de fábrica por el asistente (como `pruebas/test_fabrica.py`), con inventario y, si se pide, datos de pago.

    `al_ver(paso, respuesta)` se llama con cada pantalla del asistente que se abre.
    """
    c = Client()
    ver = al_ver or (lambda paso, respuesta: None)
    ver("inicio", c.get(reverse("asistente:inicio")))
    datos = paso_inicio(TOKEN, plantilla)
    datos["inventario"] = "on"
    respuesta = c.post(reverse("asistente:inicio"), datos)
    assert respuesta.status_code == 302, respuesta.status_code
    pasos = [("marca", {"omitir": "1"}), ("personalizar", {"seguir": "continuar"}), ("grupos", {}), ("conceptos", {}), ("credito", {})]
    if con_pago:
        pasos.append(("pago", CLABE_DATOS))
    pasos += [("caja", {}), ("reglas", {}), ("cortes", {"omitir": "1"})]
    for paso, extra in pasos:
        pagina = c.get(reverse(f"asistente:{paso}"))
        sin_5xx(pagina)
        ver(paso, pagina)
        envio = formulario(pagina, "ficha_envio")
        envio.update(extra)
        respuesta = c.post(reverse(f"asistente:{paso}"), envio)
        assert respuesta.status_code == 302, (paso, respuesta.content.decode()[:2000])
    ver("usuario", c.get(reverse("asistente:usuario")))
    respuesta = c.post(reverse("asistente:usuario"), {"usuario": "jefa", "nombre": "Jefa Ficticia", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    assert respuesta.status_code == 302 and respuesta.url == reverse("asistente:codigo"), respuesta.status_code
    ver("codigo", c.get(reverse("asistente:codigo")))
    final = c.post(reverse("asistente:codigo"), {"codigo": totp.codigo(secreto_del_asistente(), totp.paso_actual())})
    assert final.status_code == 302 and final.url == reverse("primeros_pasos"), final
    return c


def piezas_de(importe, prefijo, valores=None):
    """Descompone `importe` (centavos) en piezas de las denominaciones activas, de mayor a menor."""
    from caja.models import Denominacion

    valores = sorted(valores or Denominacion.objects.filter(activa=True).values_list("valor", flat=True), reverse=True)
    resto, piezas = importe, {}
    for valor in valores:
        cuantas, resto = divmod(resto, valor)
        if cuantas:
            piezas[f"{prefijo}{valor}"] = str(cuantas)
    assert resto == 0, f"No se puede formar {importe} con {valores}"
    return piezas


def dinero():
    """Todo lo que cuenta como «mover dinero» o dejarlo pendiente de moverse."""
    from caja.models import Arqueo, ConteoArqueo, MovimientoPiezas, RetiroCaja, ReversionRetiro, Traslado, Turno
    from cobros.models import Pago, Recibo, ReversionPago
    from inventario.models import Devolucion, Venta
    from solicitudes.models import Solicitud

    cuentas = {m.__name__: m.objects.count() for m in (Arqueo, ConteoArqueo, MovimientoPiezas, RetiroCaja, ReversionRetiro, Pago, Recibo, ReversionPago, Devolucion, Venta, Solicitud, Turno)}
    cuentas["turnos_abiertos"] = Turno.objects.filter(estado=Turno.ABIERTO).count()
    cuentas["traslados"] = sorted(Traslado.objects.values_list("pk", "estado"))
    return cuentas


NO_CUENTAN = ("auditoria_", "django_session", "envios_", "configuracion_avanceasistente", "cuentas_dispositivo", "licencias_", "django_migrations")


def filas_por_tabla():
    cuentas = {}
    with connection.cursor() as cursor:
        for tabla in connection.introspection.table_names(cursor):
            if tabla.startswith(NO_CUENTAN):
                continue
            cursor.execute(f'SELECT COUNT(*) FROM "{tabla}"')
            cuentas[tabla] = cursor.fetchone()[0]
    return cuentas


def diferencias_de_filas(antes, despues):
    return {t: (antes.get(t, 0), despues.get(t, 0)) for t in set(antes) | set(despues) if antes.get(t, 0) != despues.get(t, 0)}


class Pagina(HTMLParser):
    """Formularios POST de una pantalla, sus controles y los atributos de dependencia de lo que contienen."""

    def __init__(self):
        super().__init__()
        self.scripts = []
        self.formularios = []
        self.por_id = {}
        self.actual = None
        self.select = None
        self.huerfanos = []

    def _destino(self, atributos):
        ligado = atributos.get("form")
        if ligado and ligado in self.por_id:
            return self.por_id[ligado]
        return self.actual

    def handle_starttag(self, etiqueta, atributos):
        atributos = dict(atributos)
        if etiqueta == "script" and atributos.get("src"):
            self.scripts.append(atributos["src"])
        if etiqueta == "form":
            self.actual = {"metodo": (atributos.get("method") or "get").lower(), "opciones": {}, "dependencias": [], "botones": 0, "atributos": atributos}
            self.formularios.append(self.actual)
            if atributos.get("id"):
                self.por_id[atributos["id"]] = self.actual
            return
        destino = self._destino(atributos)
        if "data-depende-de" in atributos:
            regla = {"de": atributos["data-depende-de"], "mostrar": atributos.get("data-mostrar-si"), "ocultar": atributos.get("data-ocultar-si"), "etiqueta": etiqueta, "nombre": atributos.get("name") or atributos.get("id") or ""}
            (destino["dependencias"] if destino is not None else self.huerfanos).append(regla)
        if destino is None:
            return
        tipo = (atributos.get("type") or "").lower()
        nombre = atributos.get("name")
        if etiqueta == "button" and tipo in ("", "submit") or etiqueta == "input" and tipo in ("submit", "image"):
            destino["botones"] += 1
        if etiqueta == "input" and nombre and tipo not in ("submit", "button", "image", "reset"):
            valores = destino["opciones"].setdefault(nombre, set())
            if tipo == "checkbox":
                valores.add(atributos.get("value") or "on")
            elif tipo in ("radio", "hidden"):
                valores.add(atributos.get("value") or "")
            else:
                valores.add(None)  # campo libre: cualquier valor
        elif etiqueta in ("select", "textarea") and nombre:
            destino["opciones"].setdefault(nombre, set())
            if etiqueta == "select":
                self.select = (destino, nombre)
            else:
                destino["opciones"][nombre].add(None)
        elif etiqueta == "option" and self.select:
            formulario_select, nombre_select = self.select
            formulario_select["opciones"][nombre_select].add(atributos.get("value", ""))

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self.actual = None
        elif etiqueta == "select":
            self.select = None


def leer_pagina(html):
    lector = Pagina()
    lector.feed(html)
    return lector


def carga_script_del_bloqueo(lector):
    return any(re.search(r"(^|/)" + re.escape(SCRIPT_BLOQUEO) + r"(\?|$|\.)", src) or src.split("?")[0].endswith(SCRIPT_BLOQUEO) for src in lector.scripts)


def problemas_de_dependencias(html):
    """Cada data-depende-de nombra un campo del mismo formulario y sus valores existen entre las opciones de ese campo."""
    lector = leer_pagina(html)
    malos = []
    for regla in lector.huerfanos:
        malos.append(f"{regla['nombre'] or regla['etiqueta']}: data-depende-de={regla['de']!r} fuera de un formulario")
    for numero, form in enumerate(lector.formularios):
        for regla in form["dependencias"]:
            quien = regla["nombre"] or regla["etiqueta"]
            if regla["de"] not in form["opciones"]:
                malos.append(f"formulario {numero}, {quien}: depende de {regla['de']!r}, que no es campo de ese formulario")
                continue
            opciones = form["opciones"][regla["de"]]
            if None in opciones:
                continue
            for atributo in ("mostrar", "ocultar"):
                for valor in (regla[atributo] or "").split():
                    if valor not in opciones:
                        malos.append(f"formulario {numero}, {quien}: data-{atributo}-si={valor!r} no es opción de {regla['de']!r} ({sorted(opciones)})")
    return malos
