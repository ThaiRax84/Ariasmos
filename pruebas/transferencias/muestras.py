import io
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nucleo import clabe, matricula

LEYENDA = """
<a id="btnEstadosPago" class="textoFormatosDescarga">Descripci&oacute;n de los estados del pago [+]</a>
<div class="descripcion oculta">
<div id="desc_EnProceso"><h4>En proceso</h4><p>El SPEI&reg; ha recibido la instrucci&oacute;n de pago, pero no la ha liquidado.</p></div>
<div id="desc_Liquidado"><h4>Liquidado</h4><p>El pago ha sido liquidado en el SPEI&reg;.</p></div>
<div id="desc_Devuelto"><h4>Devuelto</h4><p>El pago fue devuelto por la instituci&oacute;n del beneficiario.</p></div>
<div id="desc_No_encontrado"><h4>No encontrado</h4><p>Operaci&oacute;n no encontrada. El SPEI no ha recibido una orden de pago que cumpla con el criterio de b&uacute;squeda especificado.</p></div>
</div>
"""


def una_clabe(banco, cuenta="18000123456789"):
    primeros = (banco + cuenta)[:17]
    return primeros + clabe.digito_verificador(primeros)


NEGOCIO = una_clabe("014", "18065501234567")
PADRE = una_clabe("012", "18001122334455")


def una_matricula(cuerpo):
    return cuerpo + matricula.digito_verificador(cuerpo)


def xml_cep(clave="MBAN01002612010012345678", monto="3500.00", cuenta=NEGOCIO, ordenante=PADRE, concepto="COLEGIATURA", tipo="1",
            fecha="2026-12-01", abono=("01122026", "101522"), emisor="BBVA MEXICO", receptor="SANTANDER", nombre="MARIA PEREZ LOPEZ"):
    cadena = f"||{tipo}|{fecha[8:10]}{fecha[5:7]}{fecha[:4]}|{abono[0]}|{abono[1]}|90000|{emisor}|{nombre}|40|{ordenante}|PELM800101AB1|{receptor}|COLEGIO EJEMPLO SC|40|{cuenta}|CEJ010101AA1|{concepto}|0.00|{monto}|NA|NA|0|0|NA|0|0.00|NA||SELLO"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\r\n'
        f'<SPEI_Tercero FechaOperacion="{fecha}" Hora="10:15:22" ClaveSPEI="40014" sello="SELLO" numeroCertificado="00000100000100000001" '
        f'cadenaCDA="{cadena}" claveRastreo="{clave}">\r\n'
        f'    <Beneficiario BancoReceptor="{receptor}" Nombre="COLEGIO EJEMPLO SC" TipoCuenta="40" Cuenta="{cuenta}" RFC="CEJ010101AA1" Concepto="{concepto}" IVA="0.00" MontoPago="{monto}"/>\r\n'
        f'    <Ordenante BancoEmisor="{emisor}" Nombre="{nombre}" TipoCuenta="40" Cuenta="{ordenante}" RFC="PELM800101AB1"/>\r\n'
        "</SPEI_Tercero>"
    ).encode("utf-8")


def html_descarga():
    return (
        '<div class="bg-banxico title-bar"><i class="icono-header icon-download"></i> Descargar CEP</div>'
        '<div class="generaComprobantes"><h2>Gracias por utilizar el servicio de descarga de CEP</h2>'
        '<div id="dSeleccionaFormato">Haga clic sobre el &iacute;cono para descargar el CEP.<br />'
        '<a href="descarga.do?formato=PDF">PDF</a><a href="descarga.do?formato=XML">XML</a><a href="descarga.do?formato=ZIP">ZIP</a></div></div>'
    ).encode("utf-8")


def _tabla(estado, clave, referencia, monto, cuenta):
    return (
        '<table id="xxx" class="styled-table vertical"><tbody>'
        f"<tr><td>Número de Referencia</td><td>{referencia}</td></tr>"
        f"<tr><td>Clave de Rastreo</td><td>{clave}</td></tr>"
        "<tr><td>Instituci&oacute;n emisora del pago</td><td>BBVA MEXICO</td></tr>"
        "<tr><td>Instituci&oacute;n receptora del pago</td><td>SANTANDER</td></tr>"
        f"<tr><td>Estado del pago en Banxico</td><td>{estado}</td></tr>"
        "<tr><td>Fecha y hora de recepción</td><td>01/12/2026 10:15:20</td></tr>"
        f'<tr class="columna-cuenta"><td>Cuenta Beneficiaria</td><td>{cuenta}</td></tr>'
        f'<tr class="columna-monto"><td>Monto</td><td>{monto}</td></tr>'
        "</tbody></table>"
    )


def html_estado(estado="Liquidado", clave="MBAN01002612010012345678", referencia="1234567", monto="3500.00", cuenta=NEGOCIO, extra=0, aviso=True):
    tablas = _tabla(estado, clave, referencia, monto, cuenta) + "".join(_tabla(estado, f"{clave}{i}", referencia, monto, cuenta) for i in range(extra))
    mensaje = "<strong>Lo sentimos, por el momento no es posible generar el CEP. Con la información proporcionada se identificó el siguiente pago:</strong>" if aviso else ""
    return (
        '<div class="bg-banxico title-bar">Informaci&oacute;n del estado del pago</div><div class="cuerpo-msg">'
        f'<div id="consultaMISPEI"><div class="info">{mensaje}</div>{tablas}</div></div>{LEYENDA}'
    ).encode("utf-8")


def html_no_encontrado(cual="operacion"):
    if cual == "pago":
        texto = "[BE] No se encontró ningún pago con la información proporcionada. Verifique e intente nuevamente."
    else:
        texto = "Lo sentimos, por el momento no es posible generar el CEP. Operación no encontrada. El SPEI no ha recibido una orden de pago que cumpla con el criterio de búsqueda especificado."
    return f'<div id="consultaMISPEI"><div class="info"><strong>{texto}</strong></div></div>{LEYENDA}<input type="hidden" name="varHideCaptcha" value="true"/>'.encode("utf-8")


def html_captcha():
    return b'<div class="info"><p>La imagen de seguridad no fue ingresada correctamente. Favor de validar.</p></div><input type="hidden" name="varHideCaptcha" value="false"/>'


def html_exceso():
    return b"<html><body><h1>Lo sentimos, pero ha excedido el n&uacute;mero m&aacute;ximo de consultas en este portal. Favor de intentar nuevamente m&aacute;s tarde.</h1></body></html>"


def pdf_cep(clave="MBAN01002612010012345678", referencia="1234567", monto="$ 3,500.00", concepto="COLEGIATURA"):
    lineas = [
        "Fecha de consulta 1 de diciembre de 2026", "COMPROBANTE ELECTRONICO DE PAGO", "Concepto del pago", "Monto", "IVA",
        "Referencia numérica", "Clave de rastreo", "01 de diciembre de 2026", concepto, monto, "$ 0.00", referencia, clave,
        "Fecha de operación en el SPEI", "Ordenante", "Beneficiario",
    ]
    return pdf_de(lineas)


def pdf_de(lineas, clave=None):
    from reportlab.pdfgen import canvas

    salida = io.BytesIO()
    hoja = canvas.Canvas(salida, encrypt=clave)
    y = 800
    for linea in lineas:
        hoja.drawString(50, y, linea)
        y -= 16
    hoja.showPage()
    hoja.save()
    return salida.getvalue()


class Guion:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.pedidos = []
        self.sesiones = 0

    def __call__(self, ajustes):
        self.sesiones += 1
        self.ajustes = ajustes

        def pedir(metodo, ruta, datos=None):
            self.pedidos.append((metodo, ruta, datos))
            respuesta = self.respuestas.pop(0)
            if isinstance(respuesta, Exception):
                raise respuesta
            return respuesta

        return pedir


INICIO = (200, b"<html>CEP</html>")


class Servidor(BaseHTTPRequestHandler):
    vistos = []

    def log_message(self, *args):
        pass

    def _responder(self, cuerpo, galleta=False):
        self.send_response(200)
        if galleta:
            self.send_header("Set-Cookie", "JSESSIONID=abc; Path=/")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        self.vistos.append(("GET", self.path, self.headers.get("User-Agent"), self.headers.get("Cookie")))
        if self.path.endswith("/cep/"):
            return self._responder(b"<html>inicio</html>", galleta=True)
        if "formato=XML" in self.path:
            return self._responder(xml_cep())
        if "formato=PDF" in self.path:
            return self._responder(pdf_cep())
        if "instituciones.do" in self.path:
            return self._responder(b'{"instituciones": [["40012", "BBVA MEXICO"], ["40014", "SANTANDER"], ["90999", "NUEVA"]]}')
        self._responder(b"x" * 5000)

    def do_POST(self):
        largo = int(self.headers.get("Content-Length", 0))
        self.vistos.append(("POST", self.path, self.rfile.read(largo).decode(), self.headers.get("Cookie")))
        self._responder(html_descarga())


@contextmanager
def servidor_local():
    Servidor.vistos = []
    http = ThreadingHTTPServer(("127.0.0.1", 0), Servidor)
    hilo = threading.Thread(target=http.serve_forever, daemon=True)
    hilo.start()
    try:
        yield f"http://127.0.0.1:{http.server_address[1]}/cep/"
    finally:
        http.shutdown()
        http.server_close()
