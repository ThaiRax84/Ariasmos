import html
import http.client
import http.cookiejar
import io
import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

CONFIRMADO = "confirmado"
NO_ENCONTRADO = "no_encontrado"
PENDIENTE = "pendiente"
DEVUELTO = "devuelto"
CANCELADO = "cancelado"
NO_DISPONIBLE = "no_disponible"

RASTREO = "rastreo"
REFERENCIA = "referencia"
TIPO_CRITERIO = {RASTREO: "T", REFERENCIA: "R"}

ZONA_BANXICO = ZoneInfo("America/Mexico_City")

ESTADOS_BANXICO = {
    "liquidado": PENDIENTE,
    "en proceso": PENDIENTE,
    "devuelto": DEVUELTO,
    "en proceso de devolucion": DEVUELTO,
    "retornado": DEVUELTO,
    "cancelado": CANCELADO,
    "rechazado": CANCELADO,
    "no liquidado": CANCELADO,
    "no encontrado": NO_ENCONTRADO,
}

MARCAS_NO_ENCONTRADO = (
    "no se encontro ningun pago con la informacion proporcionada",
    "el spei no ha recibido una orden de pago que cumpla",
    "operacion no encontrada",
)
MARCA_EXCESO = "excedido el numero maximo de consultas"
MARCA_IMAGEN = "la imagen de seguridad no fue ingresada"
CAPTCHA_VISIBLE = re.compile(rb"name=['\"]varHideCaptcha['\"][^>]*value=['\"]false", re.IGNORECASE)
ES_XML = re.compile(rb"\s*(?:\xef\xbb\xbf)?\s*<(?:\?xml|SPEI_Tercero)")


@dataclass(frozen=True)
class Ajustes:
    base_url: str = "https://www.banxico.org.mx/cep/"
    agente: str = "Ariasmos/1.0 (programa de cobro; consulta de CEP de transferencias recibidas)"
    espera: float = 10.0
    limite_total: float = 30.0
    max_bytes: int = 2_000_000
    maximo_consultas: int = 4
    ventana: float = 15.0
    con_pdf: bool = True


AJUSTES = Ajustes()


@dataclass(frozen=True)
class Cuenta:
    nombre: str = ""
    banco: str = ""
    cuenta: str = ""
    rfc: str = ""
    tipo_cuenta: str = ""


@dataclass(frozen=True)
class Resultado:
    estado: str
    motivo: str = ""
    estado_banxico: str = ""
    criterio: str = ""
    clave_rastreo: str = ""
    referencia: str = ""
    fecha_operacion: date = None
    abono: datetime = None
    monto: int = None
    ordenante: Cuenta = None
    beneficiario: Cuenta = None
    concepto: str = ""
    emisor: str = ""
    receptor: str = ""
    tipo_pago: int = None

    @property
    def confirmado(self):
        return self.estado == CONFIRMADO

    def datos(self):
        valores = asdict(self)
        valores["fecha_operacion"] = self.fecha_operacion.isoformat() if self.fecha_operacion else None
        valores["abono"] = self.abono.isoformat() if self.abono else None
        return valores

    def como_aviso(self):
        ordenante = self.ordenante or Cuenta()
        return {
            "folio": self.clave_rastreo, "fecha": self.abono.date() if self.abono else self.fecha_operacion, "importe": self.monto,
            "referencia": self.referencia, "concepto": self.concepto, "hora": self.abono.strftime("%H:%M:%S") if self.abono else "",
            "cuenta_pagador": ordenante.cuenta, "nombre_pagador": ordenante.nombre, "banco_origen": ordenante.banco, "rastreo": self.clave_rastreo,
        }


class Falla(Exception):
    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


class Limitador:
    def __init__(self, maximo=4, ventana=15.0, reloj=time.monotonic):
        self.maximo = maximo
        self.ventana = ventana
        self.reloj = reloj
        self._marcas = deque()
        self._candado = threading.Lock()

    def tomar(self):
        with self._candado:
            ahora = self.reloj()
            while self._marcas and ahora - self._marcas[0] >= self.ventana:
                self._marcas.popleft()
            if len(self._marcas) >= self.maximo:
                return False
            self._marcas.append(ahora)
            return True


_LIMITADORES = {}
_CANDADO_LIMITADORES = threading.Lock()


def limitador_para(ajustes):
    llave = (ajustes.maximo_consultas, ajustes.ventana)
    with _CANDADO_LIMITADORES:
        if llave not in _LIMITADORES:
            _LIMITADORES[llave] = Limitador(*llave)
        return _LIMITADORES[llave]


def plano(texto):
    texto = unicodedata.normalize("NFKD", html.unescape(texto)).encode("ascii", "ignore").decode("ascii")
    return " ".join(texto.lower().split())


def monto_texto(centavos):
    return f"{centavos // 100}.{centavos % 100:02d}"


def a_centavos(texto):
    try:
        valor = Decimal(str(texto).replace(",", "").replace("$", "").strip())
    except InvalidOperation:
        return None
    if not valor.is_finite() or valor <= 0 or valor != valor.quantize(Decimal("0.01")):
        return None
    return int(valor * 100)


def _digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


class _Navegador(urllib.request.HTTPRedirectHandler):
    def __init__(self, host):
        self.host = host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).hostname != self.host:
            raise Falla("redireccion_ajena")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def transporte_urllib(ajustes):
    base = urllib.parse.urlsplit(ajustes.base_url)
    abridor = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _Navegador(base.hostname))
    cabeceras = {"User-Agent": ajustes.agente, "Accept-Language": "es-MX,es;q=0.9", "Referer": ajustes.base_url}

    def pedir(metodo, ruta, datos=None):
        cuerpo = urllib.parse.urlencode(datos).encode("ascii") if datos is not None else None
        extra = {"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"} if datos is not None else {}
        solicitud = urllib.request.Request(urllib.parse.urljoin(ajustes.base_url, ruta), data=cuerpo, method=metodo, headers={**cabeceras, **extra})
        try:
            with abridor.open(solicitud, timeout=ajustes.espera) as respuesta:
                return respuesta.status, respuesta.read(ajustes.max_bytes + 1)
        except urllib.error.HTTPError as error:
            return error.code, b""
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            raise Falla("red")

    return pedir


class _Tablas(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tablas, self._fila, self._celda = [], None, None

    def handle_starttag(self, etiqueta, atributos):
        if etiqueta == "table":
            self.tablas.append({})
        elif etiqueta == "tr":
            self._fila = []
        elif etiqueta == "td" and self._fila is not None:
            self._celda = []

    def handle_endtag(self, etiqueta):
        if etiqueta == "td" and self._celda is not None:
            self._fila.append(" ".join("".join(self._celda).split()))
            self._celda = None
        elif etiqueta == "tr" and self._fila is not None:
            if len(self._fila) == 2 and self.tablas:
                self.tablas[-1][plano(self._fila[0])] = self._fila[1]
            self._fila = None

    def handle_data(self, datos):
        if self._celda is not None:
            self._celda.append(datos)


def pagos_en_tablas(cuerpo):
    lector = _Tablas()
    lector.feed(cuerpo.decode("utf-8", "replace"))
    return [t for t in lector.tablas if "clave de rastreo" in t and "estado del pago en banxico" in t]


def clasificar(cuerpo):
    if b"meta:stats=ERR" in cuerpo:
        return "datos_rechazados"
    texto = plano(cuerpo.decode("utf-8", "replace"))
    if MARCA_EXCESO in texto:
        return "exceso_consultas"
    if CAPTCHA_VISIBLE.search(cuerpo) or MARCA_IMAGEN in texto:
        return "captcha"
    if pagos_en_tablas(cuerpo):
        return "estado"
    if any(marca in texto for marca in MARCAS_NO_ENCONTRADO):
        return NO_ENCONTRADO
    if b"descarga.do?formato=XML" in cuerpo:
        return "descarga"
    return "formato"


def _rechazar_dtd(cuerpo):
    cabeza = cuerpo.upper()
    if b"<!DOCTYPE" in cabeza or b"<!ENTITY" in cabeza:
        raise Falla("formato")


def _cuenta(elemento, banco):
    if elemento is None:
        raise Falla("formato")
    a = elemento.attrib
    return Cuenta(a.get("Nombre", ""), a.get(banco, ""), a.get("Cuenta", ""), a.get("RFC", ""), a.get("TipoCuenta", ""))


def _abono(raiz, cadena):
    try:
        if len(cadena) > 5 and re.fullmatch(r"\d{8}", cadena[4]) and re.fullmatch(r"\d{6}", cadena[5]):
            return datetime.strptime(cadena[4] + cadena[5], "%d%m%Y%H%M%S").replace(tzinfo=ZONA_BANXICO)
        return datetime.fromisoformat(f"{raiz.attrib['FechaOperacion']}T{raiz.attrib['Hora']}").replace(tzinfo=ZONA_BANXICO)
    except (KeyError, ValueError):
        raise Falla("formato")


def leer_xml(cuerpo):
    _rechazar_dtd(cuerpo)
    try:
        raiz = ET.fromstring(cuerpo)
    except ET.ParseError:
        raise Falla("formato")
    if raiz.tag != "SPEI_Tercero":
        raise Falla("formato")
    beneficiario = raiz.find("Beneficiario")
    cadena = raiz.attrib.get("cadenaCDA", "").split("|")
    monto = a_centavos(beneficiario.attrib.get("MontoPago", "")) if beneficiario is not None else None
    if monto is None:
        raise Falla("formato")
    try:
        operacion = date.fromisoformat(raiz.attrib.get("FechaOperacion", ""))
    except ValueError:
        raise Falla("formato")
    return Resultado(
        CONFIRMADO, estado_banxico="CEP", clave_rastreo=raiz.attrib.get("claveRastreo", "").strip(), fecha_operacion=operacion, abono=_abono(raiz, cadena),
        monto=monto, ordenante=_cuenta(raiz.find("Ordenante"), "BancoEmisor"), beneficiario=_cuenta(beneficiario, "BancoReceptor"),
        concepto=beneficiario.attrib.get("Concepto", "").strip(), tipo_pago=int(cadena[2]) if len(cadena) > 2 and cadena[2].isdigit() else None,
    )


def referencia_de_pdf(contenido, clave):
    try:
        from pypdf import PdfReader

        lector = PdfReader(io.BytesIO(contenido), strict=False)
        if lector.is_encrypted or len(lector.pages) > 3:
            return ""
        lineas = [l.strip() for p in lector.pages for l in (p.extract_text() or "").splitlines() if l.strip()]
    except Exception:
        return ""
    if not any(clave in linea for linea in lineas):
        return ""
    junto = re.search(r"referencia num[eé]rica[ \t]*:?[ \t]*\n?[ \t]*(\d{1,7})[ \t]*$", "\n".join(lineas), re.IGNORECASE | re.MULTILINE)
    if junto:
        return junto.group(1)
    previa = lineas[lineas.index(clave) - 1] if clave in lineas[1:] else ""
    return previa if re.fullmatch(r"\d{1,7}", previa) else ""


@dataclass(frozen=True)
class Consulta:
    fecha: date
    criterio: str
    valor: str
    emisor: str
    receptor: str
    cuenta: str
    monto: int
    solo_estado: bool = False

    def formulario(self):
        return {
            "tipoCriterio": TIPO_CRITERIO[self.criterio], "fecha": self.fecha.strftime("%d-%m-%Y"), "criterio": self.valor,
            "emisor": self.emisor, "receptor": self.receptor, "cuenta": self.cuenta, "receptorParticipante": "0",
            "monto": monto_texto(self.monto), "captcha": "c", "tipoConsulta": "0" if self.solo_estado else "1",
        }


def errores(consulta):
    c = consulta
    if not isinstance(c.fecha, date):
        return "fecha"
    if c.criterio not in TIPO_CRITERIO:
        return "criterio"
    if c.criterio == RASTREO and not re.fullmatch(r"[A-Za-z0-9]{1,30}", c.valor or ""):
        return "clave_rastreo"
    if c.criterio == REFERENCIA and not re.fullmatch(r"\d{1,7}", c.valor or ""):
        return "referencia"
    if not re.fullmatch(r"\d{4,5}", c.emisor or "") or not re.fullmatch(r"\d{4,5}", c.receptor or ""):
        return "institucion"
    if not re.fullmatch(r"\d{10,18}", c.cuenta or ""):
        return "cuenta"
    if type(c.monto) is not int or c.monto <= 0:
        return "monto"
    return ""


class _Sesion:
    def __init__(self, pedir, ajustes):
        self.pedir, self.ajustes = pedir, ajustes
        self.limite = time.monotonic() + ajustes.limite_total

    def __call__(self, metodo, ruta, datos=None):
        if time.monotonic() > self.limite:
            raise Falla("tiempo")
        estado, cuerpo = self.pedir(metodo, ruta, datos)
        if len(cuerpo) > self.ajustes.max_bytes:
            raise Falla("respuesta_grande")
        if estado >= 500:
            raise Falla("servidor")
        if estado >= 400 or not cuerpo:
            raise Falla("http")
        return cuerpo


def _coincide(resultado, consulta):
    if consulta.criterio == RASTREO and resultado.clave_rastreo.upper() != consulta.valor.upper():
        return False
    if resultado.monto is not None and resultado.monto != consulta.monto:
        return False
    cuenta = _digitos(resultado.beneficiario.cuenta) if resultado.beneficiario else ""
    return not cuenta or cuenta == consulta.cuenta


def _completar(resultado, consulta, **cambios):
    base = {"criterio": consulta.criterio, "emisor": consulta.emisor, "receptor": consulta.receptor}
    if consulta.criterio == REFERENCIA:
        base["referencia"] = consulta.valor
    return replace(resultado, **{**base, **cambios})


def _de_tabla(cuerpo, consulta):
    tablas = pagos_en_tablas(cuerpo)
    if consulta.criterio == RASTREO:
        tablas = [t for t in tablas if t.get("clave de rastreo", "").upper() == consulta.valor.upper()]
    if not tablas:
        return Resultado(NO_DISPONIBLE, motivo="no_coincide")
    if len(tablas) > 1:
        return Resultado(NO_DISPONIBLE, motivo="varios_pagos")
    tabla = tablas[0]
    texto_estado = tabla["estado del pago en banxico"]
    estado = ESTADOS_BANXICO.get(plano(texto_estado))
    if estado is None:
        return Resultado(NO_DISPONIBLE, motivo="formato", estado_banxico=texto_estado)
    parcial = Resultado(
        estado, estado_banxico=texto_estado, clave_rastreo=tabla["clave de rastreo"], referencia=_digitos(tabla.get("numero de referencia", ""))[:7],
        monto=a_centavos(tabla.get("monto", "")), beneficiario=Cuenta(cuenta=_digitos(tabla.get("cuenta beneficiaria", ""))),
    )
    if not _coincide(parcial, consulta):
        return Resultado(NO_DISPONIBLE, motivo="no_coincide", estado_banxico=texto_estado)
    return _completar(parcial, consulta)


def _con_cep(sesion, consulta, ajustes):
    xml = sesion("GET", "descarga.do?formato=XML")
    if not ES_XML.match(xml):
        tipo = clasificar(xml)
        raise Falla(tipo if tipo in ("exceso_consultas", "captcha") else "formato")
    resultado = leer_xml(xml)
    if not _coincide(resultado, consulta):
        return Resultado(NO_DISPONIBLE, motivo="no_coincide")
    if consulta.criterio == REFERENCIA:
        return _completar(resultado, consulta)
    return _completar(resultado, consulta, referencia=_referencia(sesion, resultado, ajustes))


def _referencia(sesion, resultado, ajustes):
    if not ajustes.con_pdf:
        return ""
    try:
        return referencia_de_pdf(sesion("GET", "descarga.do?formato=PDF"), resultado.clave_rastreo)
    except Falla:
        return ""


def _preguntar(sesion, consulta, ajustes):
    sesion("GET", "")
    pagina = sesion("POST", "valida.do", consulta.formulario())
    tipo = clasificar(pagina)
    if tipo == "estado":
        return _de_tabla(pagina, consulta)
    if tipo == NO_ENCONTRADO:
        return _completar(Resultado(NO_ENCONTRADO), consulta)
    if tipo == "descarga" and not consulta.solo_estado:
        return _con_cep(sesion, consulta, ajustes)
    raise Falla(tipo if tipo != "descarga" else "formato")


def consultar(fecha, criterio, valor, emisor, receptor, cuenta, monto_centavos, *, solo_estado=False, ajustes=AJUSTES, transporte=None, limitador=None):
    fecha = fecha.date() if isinstance(fecha, datetime) else fecha
    consulta = Consulta(fecha, criterio, str(valor or "").strip(), str(emisor or "").strip(), str(receptor or "").strip(), _digitos(cuenta), monto_centavos, solo_estado)
    problema = errores(consulta)
    if problema:
        return Resultado(NO_DISPONIBLE, motivo=f"datos_invalidos:{problema}")
    if consulta.emisor == consulta.receptor:
        return Resultado(NO_DISPONIBLE, motivo="mismo_banco")
    if not (limitador or limitador_para(ajustes)).tomar():
        return Resultado(NO_DISPONIBLE, motivo="limite_local")
    sesion = _Sesion((transporte or transporte_urllib)(ajustes), ajustes)
    try:
        return _preguntar(sesion, consulta, ajustes)
    except Falla as falla:
        return Resultado(NO_DISPONIBLE, motivo=falla.motivo)


def instituciones_del_dia(fecha, *, ajustes=AJUSTES, transporte=None, limitador=None):
    if not (limitador or limitador_para(ajustes)).tomar():
        raise Falla("limite_local")
    sesion = _Sesion((transporte or transporte_urllib)(ajustes), ajustes)
    sesion("GET", "")
    cuerpo = sesion("GET", "instituciones.do?" + urllib.parse.urlencode({"fecha": fecha.strftime("%d-%m-%Y")}))
    try:
        datos = json.loads(cuerpo.decode("utf-8"))
        return [(str(clave).strip(), str(nombre).strip()) for clave, nombre in datos["instituciones"]]
    except (ValueError, KeyError, TypeError):
        raise Falla("formato")
