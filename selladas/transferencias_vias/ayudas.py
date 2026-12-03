"""Ayudas de la vuelta 3 de la fase 18b: cuentas, comprobantes con `cep.consultar` sustituido, estados de cuenta en PDF y CSV y familias.

Todo es inventado: nombres, cuentas, claves de rastreo y matrículas. Nada sale a Internet ni espera.
"""
import hashlib
import itertools
from collections import Counter
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from banco import conciliacion
from banco.models import CuentaBancaria, Importacion, MovimientoBancario
from cobros.models import Pago, ReversionPago
from configuracion.models import Parametro
from pruebas.banco_ayudas import CLABE, cuenta_principal, estado, pdf, spei
from pruebas.conftest import cliente
from pruebas.libro_ayudas import preparar_conceptos, titular_activo
from pruebas.test_topes_banco import GRANDE, fijar_topes
from titulares.models import Familia
from transferencias import cep, servicios
from transferencias.models import Comprobante

CLAVE = "MBAN01002612010012345678"
OTRA_CLAVE = "MBAN01002612010087654321"
EMISOR = "40012"
ZONA = cep.ZONA_BANXICO
IMPORTE = 100000  # $1,000.00 en centavos: igual al adeudo de un alumno nuevo, así la carpeta no retiene por excedente
CUENTA_PAGADOR = "012180011223344558"
_huellas = itertools.count(1)


def hoy():
    return timezone.localdate()


def fijar(clave, valor):
    Parametro.objects.update_or_create(clave=clave, defaults={"valor": str(valor)})


# ---------- Comprobantes (vía «comprobante») ----------

def abono(clave=CLAVE, monto=IMPORTE, concepto="", referencia="", dia=None, cuenta=CUENTA_PAGADOR):
    """Lo que respondería Banxico para una transferencia confirmada. `dia` pasado: abono a las 10:00 de ese día."""
    momento = datetime.now(ZONA) - timedelta(minutes=5) if dia is None or dia >= hoy() else datetime.combine(dia, time(10, 0), tzinfo=ZONA)
    return cep.Resultado(
        cep.CONFIRMADO, clave_rastreo=clave, referencia=referencia, abono=momento, monto=monto, concepto=concepto,
        ordenante=cep.Cuenta(nombre="Persona ficticia", banco="BBVA", cuenta=cuenta), beneficiario=cep.Cuenta(cuenta=CLABE),
    )


def datos(clave=CLAVE, monto=IMPORTE, dia=None):
    return {"clave_rastreo": clave, "monto": monto, "emisor": EMISOR, "fecha": dia or hoy()}


def recibir(escuela, resultado, clave=CLAVE, monto=IMPORTE, dia=None):
    """Recepción registra el comprobante; `cep.consultar` responde `resultado` sin salir a Internet."""
    escuela.responder(resultado)
    c = servicios.registrar("recepcion", datos(clave, monto, dia), escuela.personas["op"])
    c.refresh_from_db()
    return c


def del_comprobante(clave=CLAVE):
    """El movimiento que creó el comprobante al llegar (vía comprobante), ligado o no."""
    return MovimientoBancario.objects.get(importacion__origen=Importacion.AVISO, rastreo=clave)


# ---------- Estados de cuenta (vías «PDF del mes» y «archivo CSV») ----------

def importar_csv(usuario, filas, descripcion=None):
    """filas: [(dia, referencia, concepto, importe_en_centavos)]; se sube por la vista de Conciliación.
    Con `descripcion`, el archivo trae una quinta columna con ese texto y se asigna como descripción (cambia la huella)."""
    extra = f",{descripcion}" if descripcion is not None else ""
    texto = "fecha,referencia,concepto,importe" + (",descripcion" if descripcion is not None else "") + "\n"
    texto += "".join(f"{d:%d/%m/%Y},{r},{c},{i // 100}.{i % 100:02d}{extra}\n" for d, r, c, i in filas)
    c = cliente(usuario)
    r = c.post(reverse("conciliacion:importar"), {"archivo": SimpleUploadedFile("movimientos.csv", texto.encode()), "cuenta": cuenta_principal().pk})
    columnas = {"fecha": "0", "referencia": "1", "concepto": "2", "importe": "3"}
    if descripcion is not None:
        columnas["descripcion"] = "4"
    r2 = c.post(r.url, columnas)
    assert r2.status_code == 302, r2.content.decode()[-1500:]
    c.post(r2.url)
    importacion = Importacion.objects.order_by("-id").first()
    assert importacion.adaptador == Importacion.ARCHIVO and importacion.lista.count() == len(filas)
    return importacion


def csv_uno(usuario, referencia, concepto, dia=None, importe=IMPORTE, descripcion=None):
    return importar_csv(usuario, [(dia or hoy(), referencia, concepto, importe)], descripcion).lista.get()


def importar_pdf(usuario, movimientos):
    """movimientos: renglones `spei(...)` del mes en curso; se sube por la vista de Conciliación."""
    c = cliente(usuario)
    r = c.post(reverse("conciliacion:importar"), {"archivo": SimpleUploadedFile("estado.pdf", pdf(estado(movimientos, mes=hoy().month, anio=hoy().year)))})
    c.post(r.url)
    importacion = Importacion.objects.order_by("-id").first()
    assert importacion.adaptador == Importacion.ESTADO_PDF and importacion.lista.filter(sentido=MovimientoBancario.ABONO).count() == len(movimientos)
    return importacion


def pdf_uno(usuario, referencia="", concepto="", rastreo=CLAVE, importe=IMPORTE):
    return importar_pdf(usuario, [spei(hoy().day, importe, referencia=referencia, concepto=concepto, rastreo=rastreo)]).lista.get()


def importar_carpeta(concepto, dia=None, importe=IMPORTE, referencia="", cuenta_pagador=""):
    """Un CSV que deja la carpeta vigilada (vía archivo CSV, igual que el que se sube a mano)."""
    numero = next(_huellas)
    fila = {
        "fecha": (dia or hoy()).isoformat(), "folio": "", "descripcion": "ABONO", "importe": importe, "saldo": None, "sentido": "abono", "clase": "archivo",
        "hora": "", "banco_origen": "", "cuenta_pagador": cuenta_pagador, "nombre_pagador": "", "rastreo": "", "referencia": referencia,
        "concepto": concepto, "huella": f"carpeta-vias-{numero}",
    }
    sha = hashlib.sha256(f"carpeta-vias-{numero}".encode()).hexdigest()
    return conciliacion.importar(CuentaBancaria.principal_activa(), [fila], Importacion.ARCHIVO, "carpeta.csv", sha, None, origen=Importacion.CARPETA)


def aplicar_a_mano(usuario, movimiento, titular, es_otro_pago=False):
    """Quien concilia aplica un movimiento a un titular por la ruta de Conciliación que ya existe."""
    envio = {"matricula": titular.matricula}
    if es_otro_pago:
        envio["es_otro_pago"] = "si"
    respuesta = cliente(usuario).post(reverse("conciliacion:confirmar", args=[movimiento.pk]), envio)
    assert respuesta.status_code < 500, respuesta.status_code
    return respuesta


def aplicar_en_cola(usuario, movimiento):
    """«Aplicar los elegidos» de la cola de Conciliación (otra forma de aplicar a mano, sin «es otro pago»)."""
    respuesta = cliente(usuario).post(reverse("conciliacion:aplicar_varios"), {"movimiento": [movimiento.pk]})
    assert respuesta.status_code < 500, respuesta.status_code
    return respuesta


# ---------- Lo que se comprueba ----------

def activos():
    return Pago.objects.filter(medio=Pago.BANCO).exclude(pk__in=ReversionPago.objects.values("pago"))


def pagos():
    """Pagos de banco vivos (sin revertir), contados por titular."""
    return Counter(activos().values_list("titular__nombre", flat=True))


def ligado(movimiento, raiz):
    movimiento.refresh_from_db()
    return movimiento.estado == MovimientoBancario.MISMO and movimiento.mismo_que_id == raiz.pk and movimiento.pago_id is None


def detenido(movimiento):
    movimiento.refresh_from_db()
    return movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and movimiento.pago_id is None


def familia(*titulares):
    grupo = Familia.objects.create(nombre=f"Familia ficticia {next(_huellas)}")
    type(titulares[0]).objects.filter(pk__in=[t.pk for t in titulares]).update(familia=grupo)
    for titular in titulares:
        titular.refresh_from_db()
    return grupo


@pytest.fixture
def escuela(personas, monkeypatch):
    preparar_conceptos()
    cuenta_principal()
    fijar_topes(GRANDE)
    ana = titular_activo(personas["op"], personas["sup"], "Ana")
    consultas = []

    def responder(resultado):
        monkeypatch.setattr(cep, "consultar", lambda **consulta: consultas.append(consulta) or resultado)

    def alumno(nombre):
        return titular_activo(personas["op"], personas["sup"], nombre)

    return SimpleNamespace(personas=personas, sup=personas["sup"], ana=ana, responder=responder, consultas=consultas, alumno=alumno)


def estado_comprobante(c):
    return Comprobante.objects.get(pk=c.pk)
