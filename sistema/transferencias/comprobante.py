import io
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache

from . import instituciones
from .cep import RASTREO, REFERENCIA

MAXIMO_PDF = 5 * 1024 * 1024
MAXIMO_PAGINAS = 5
MAXIMO_TEXTO = 20000
NECESARIOS = ("clave_rastreo", "fecha", "monto", "banco_emisor")
PREGUNTAS = {
    "clave_rastreo": "¿Nos compartes la clave de rastreo? Viene en el comprobante de tu transferencia.",
    "fecha": "¿Qué día hiciste la transferencia?",
    "monto": "¿Cuánto transferiste?",
    "banco_emisor": "¿Desde qué banco o aplicación se envió el dinero?",
}
MESES = {
    "enero": 1, "ene": 1, "jan": 1, "febrero": 2, "feb": 2, "marzo": 3, "mar": 3, "abril": 4, "abr": 4, "apr": 4,
    "mayo": 5, "may": 5, "junio": 6, "jun": 6, "julio": 7, "jul": 7, "agosto": 8, "ago": 8, "aug": 8,
    "septiembre": 9, "setiembre": 9, "sept": 9, "sep": 9, "set": 9, "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11, "diciembre": 12, "dic": 12, "dec": 12,
}


def _r(*patrones):
    return tuple(re.compile(r"(?<![a-z])" + p) for p in patrones)


RASTREO_FUERTE = _r(r"clave\s*de\s*rastreo", r"cve\.?\s*(?:de\s*)?rastreo", r"clave\s*rastreo", r"(?:numero|num\.?|no\.?)\s*de\s*rastreo", r"folio\s*de\s*rastreo")
RASTREO_DEBIL = _r(r"rastreo", r"referencia\s*spei", r"clave\s*spei")
MONTO = _r(r"monto", r"importe", r"cantidad")
MONTO_DEBIL = _r(r"total", r"pague", r"transferi", r"deposite", r"envie", r"mande")
REFERENCIA_NUM = _r(r"referencia\s*numerica", r"ref\.?\s*numerica", r"(?:numero|num\.?|no\.?)\s*de\s*referencia", r"referencia(?!\s*(?:spei|de\s*rastreo|interbancaria|alfanumerica))")
CONCEPTO = _r(r"concepto(?:\s*del?\s*pago)?", r"motivo(?:\s*del?\s*pago)?", r"descripcion")
EMISOR = _r(r"banco\s*(?:emisor|ordenante|remitente|de\s*origen|origen)", r"institucion\s*(?:emisora|ordenante|de\s*origen)", r"desde")
DESTINO = _r(r"banco\s*(?:de\s*)?(?:destino|receptor|beneficiario|del\s*beneficiario)", r"institucion\s*(?:receptora|beneficiaria|de\s*destino)")
CUENTA_DESTINO = _r(
    r"(?:cuenta|clabe)\s*(?:clabe\s*)?(?:de\s*)?(?:destino|beneficiari[oa]|abono|deposito)", r"a\s*la\s*cuenta", r"clabe\s*interbancaria",
    r"clabe(?![a-z ]*(?:origen|ordenante|cargo|retiro))",
)
CUENTA_ORIGEN = _r(r"(?:cuenta|clabe)\s*(?:clabe\s*)?(?:de\s*)?(?:origen|ordenante|cargo|retiro)", r"de\s*la\s*cuenta")
ETIQUETAS = RASTREO_FUERTE + RASTREO_DEBIL + MONTO + REFERENCIA_NUM + CONCEPTO + EMISOR + DESTINO + CUENTA_DESTINO + CUENTA_ORIGEN + _r(r"fecha", r"hora")

NO_ES_MONTO = re.compile(r"comision|(?<![a-z])iva(?![a-z])|saldo|disponible|limite|maxim|minim|con\s*letra")
IMPORTE = re.compile(r"(\$|mxn|m\.?n\.?)?\s*(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?(?![\d,])\s*(mxn|m\.?n\.?|pesos)?")
FECHA_NUM = re.compile(r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
FECHA_ISO = re.compile(r"(?<!\d)(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})(?!\d)")
FECHA_TEXTO = re.compile(r"(?<![a-z0-9])(\d{1,2})(?:\s+de|\s*[/.\-])?\s*([a-z]{3,10})\.?(?:\s+del?|\s*[/.\-,])?\s*(\d{4})(?!\d)")
FECHA_MES = re.compile(r"(?<![a-z])([a-z]{3,10})\.?\s+(\d{1,2}),?\s+(\d{4})(?!\d)")
FECHA_SIN_ANIO = re.compile(r"(?<![a-z0-9/.\-])(\d{1,2})\s*(?:de\s+|[/.\-]\s*)?([a-z]{3,10})\.?(?![a-z])(?!\s*(?:del?\s+|[/.\-,]\s*)?\d)")
DIA_RELATIVO = re.compile(r"(?<![a-z])(hoy|ayer)(?![a-z])")
HORA = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?")
CONTEXTO_EXCLUIDO = re.compile(r"consulta|impresion|emision|vencimiento|nacimiento|corte|limite|expedicion|(?<![a-z])alta")
CONTEXTO_PAGO = re.compile(r"operacion|aplicacion|envio|transferencia|pago|movimiento|realiz|abono|captura")
SEPARADORES = " \t:.-–—|#=*"


@dataclass(frozen=True)
class Lectura:
    legible: bool = True
    motivo: str = ""
    clave_rastreo: str = ""
    fecha: date = None
    monto: int = None
    banco_emisor: str = ""
    banco_emisor_nombre: str = ""
    banco_emisor_por: str = ""
    referencia: str = ""
    concepto: str = ""
    cuenta_destino: str = ""
    faltan: tuple = ()
    preguntas: tuple = ()


@dataclass(frozen=True)
class Preparacion:
    consulta: dict = None
    faltan: tuple = ()
    preguntas: tuple = ()
    alertas: tuple = ()


@lru_cache(maxsize=4096)
def _letra(c):
    menor = c.lower() if len(c.lower()) == 1 else c
    base = unicodedata.normalize("NFD", menor)[0]
    return base if base.isascii() else menor


def plegar(texto):
    return "".join(_letra(c) for c in texto)


class _Texto:
    def __init__(self, texto):
        self.lineas = [l.strip() for l in texto[:MAXIMO_TEXTO].replace("\r", "\n").split("\n")]
        self.lineas = [l for l in self.lineas if l]
        self.plegadas = [plegar(l) for l in self.lineas]

    def valores(self, etiquetas, excluir=None):
        for etiqueta in etiquetas:
            for i, plegada in enumerate(self.plegadas):
                if excluir is not None and excluir.search(plegada):
                    continue
                for hallazgo in etiqueta.finditer(plegada):
                    yield from self._tras(i, hallazgo.end())

    def _tras(self, i, fin):
        resto = self.lineas[i][fin:].lstrip(SEPARADORES).strip()
        if resto:
            yield resto
        if i + 1 < len(self.lineas) and not es_etiqueta(self.plegadas[i + 1]):
            yield self.lineas[i + 1]

    def lineas_con(self, etiquetas):
        return [l for l, p in zip(self.lineas, self.plegadas) if any(e.search(p) for e in etiquetas)]


def es_etiqueta(plegada):
    return any(e.match(plegada) for e in ETIQUETAS)


def _primero(valores, convertir):
    for valor in valores:
        convertido = convertir(valor)
        if convertido not in (None, ""):
            return convertido
    return None


def clave_de(valor, minimo=6):
    ficha = re.match(r"[A-Za-z0-9]+", valor.lstrip(SEPARADORES))
    if not ficha:
        return ""
    clave = ficha.group(0)
    return clave if minimo <= len(clave) <= 30 and re.search(r"\d", clave) else ""


def _sin_fechas(plegado):
    for patron in (FECHA_NUM, FECHA_ISO, FECHA_TEXTO, FECHA_MES, FECHA_SIN_ANIO, HORA):
        plegado = patron.sub(lambda h: " " * len(h.group(0)), plegado)
    return plegado


def montos_en(valor, exigir_marca=False):
    for hallazgo in IMPORTE.finditer(_sin_fechas(plegar(valor))):
        if exigir_marca and not (hallazgo.group(1) or hallazgo.group(4)):
            continue
        centavos = int(hallazgo.group(2).replace(",", "")) * 100 + int((hallazgo.group(3) or "0").ljust(2, "0"))
        if centavos > 0:
            yield centavos


def monto_de(valor):
    return next(montos_en(valor), None)


def _fecha(anio, mes, dia):
    anio = anio + 2000 if anio < 100 else anio
    try:
        resultado = date(anio, mes, dia)
    except ValueError:
        return None
    return resultado if 2000 <= resultado.year <= 2100 else None


def _sin_anio(dia, mes, hoy):
    fecha = _fecha(hoy.year, mes, dia)
    if fecha and fecha > hoy + timedelta(days=1):
        fecha = _fecha(hoy.year - 1, mes, dia)
    return fecha


def fechas_en(plegada, hoy):
    for h in FECHA_SIN_ANIO.finditer(plegada):
        if h.group(2) in MESES:
            yield h.start(), _sin_anio(int(h.group(1)), MESES[h.group(2)], hoy)
    for h in DIA_RELATIVO.finditer(plegada):
        yield h.start(), hoy if h.group(1) == "hoy" else hoy - timedelta(days=1)
    for h in FECHA_NUM.finditer(plegada):
        yield h.start(), _fecha(int(h.group(3)), int(h.group(2)), int(h.group(1)))
    for h in FECHA_ISO.finditer(plegada):
        yield h.start(), _fecha(int(h.group(1)), int(h.group(2)), int(h.group(3)))
    for h in FECHA_TEXTO.finditer(plegada):
        if h.group(2) in MESES:
            yield h.start(), _fecha(int(h.group(3)), MESES[h.group(2)], int(h.group(1)))
    for h in FECHA_MES.finditer(plegada):
        if h.group(1) in MESES:
            yield h.start(), _fecha(int(h.group(3)), MESES[h.group(1)], int(h.group(2)))


def fecha_de(valor, hoy=None):
    encontradas = sorted((p, f) for p, f in fechas_en(plegar(valor), hoy or date.today()) if f)
    return encontradas[0][1] if encontradas else None


def _puntaje(texto, i, inicio):
    contexto = texto.plegadas[i][:inicio]
    if not re.search(r"[a-z]", contexto) and i > 0:
        contexto = texto.plegadas[i - 1]
    if CONTEXTO_EXCLUIDO.search(contexto):
        return -1
    if CONTEXTO_PAGO.search(contexto):
        return 3
    return 2 if "fecha" in contexto else 1


def _fecha_del_texto(texto, hoy):
    candidatas = [
        (-_puntaje(texto, i, inicio), i, inicio, fecha)
        for i, plegada in enumerate(texto.plegadas)
        for inicio, fecha in fechas_en(plegada, hoy)
        if fecha
    ]
    candidatas = [c for c in sorted(candidatas, key=lambda c: c[:3]) if c[0] < 0]
    return candidatas[0][3] if candidatas else None


def referencia_de(valor):
    hallazgo = re.match(r"(\d{1,7})(?!\d)", valor.lstrip(SEPARADORES))
    return hallazgo.group(1) if hallazgo else ""


def concepto_de(valor):
    limpio = " ".join(valor.split())[:120]
    return limpio if re.search(r"[A-Za-z0-9]", limpio) and not es_etiqueta(plegar(limpio)) else ""


def _sin_mascaras(valor):
    return re.sub(r"(?<=\d)[ \-](?=\d)", "", valor)


def digitos_visibles(valor):
    corridas = re.findall(r"\d{3,}", _sin_mascaras(valor))
    return corridas[0][:18] if corridas else ""


def _monto_del_texto(texto):
    etiquetado = _primero(texto.valores(MONTO, NO_ES_MONTO), monto_de) or _primero(texto.valores(MONTO_DEBIL, NO_ES_MONTO), monto_de)
    if etiquetado:
        return etiquetado
    sueltos = {m for l, p in zip(texto.lineas, texto.plegadas) if not NO_ES_MONTO.search(p) for m in montos_en(l, exigir_marca=True)}
    return sueltos.pop() if len(sueltos) == 1 else None


def _destinos(texto):
    claves = set()
    for linea in texto.lineas_con(DESTINO + CUENTA_DESTINO):
        claves |= {i.clave for i in instituciones.catalogo().en_texto(linea, con_ambiguos=True)}
    for valor in texto.valores(DESTINO):
        encontrada = instituciones.catalogo().por_nombre(valor)
        if encontrada:
            claves.add(encontrada.clave)
    return claves


def _por_marca(texto, destinos):
    vistas = [i for i in instituciones.catalogo().en_texto("\n".join(texto.lineas)) if i.clave not in destinos]
    if len(vistas) == 1:
        return vistas[0]
    cabecera = [i for i in instituciones.catalogo().en_texto("\n".join(texto.lineas[:3])) if i.clave not in destinos]
    return cabecera[0] if len(cabecera) == 1 and len(vistas) > 1 else None


def _emisor(texto):
    origen = _primero(texto.valores(CUENTA_ORIGEN), digitos_visibles)
    if origen and len(origen) == 18 and instituciones.de_clabe(origen):
        return instituciones.de_clabe(origen), "clabe"
    etiquetado = _primero(texto.valores(EMISOR), lambda v: instituciones.catalogo().por_nombre(re.split(r"[,;(]| a | al | para ", v)[0]))
    if etiquetado:
        return etiquetado, "etiqueta"
    marca = _por_marca(texto, _destinos(texto))
    return (marca, "marca") if marca else (None, "")


def _faltantes(lectura):
    faltan = [c for c in NECESARIOS if not getattr(lectura, c)]
    if lectura.referencia and "clave_rastreo" in faltan:
        faltan.remove("clave_rastreo")
    return replace(lectura, faltan=tuple(faltan), preguntas=tuple(PREGUNTAS[c] for c in faltan))


def leer_texto(texto, hoy=None):
    hoy = hoy or date.today()
    texto = _Texto(str(texto or ""))
    if not texto.lineas:
        return _ilegible("vacio")
    banco, por = _emisor(texto)
    lectura = Lectura(
        clave_rastreo=_primero(texto.valores(RASTREO_FUERTE), clave_de) or _primero(texto.valores(RASTREO_DEBIL), lambda v: clave_de(v, 10)) or _sola(texto),
        fecha=_fecha_del_texto(texto, hoy), monto=_monto_del_texto(texto), referencia=_primero(texto.valores(REFERENCIA_NUM), referencia_de) or "",
        concepto=_primero(texto.valores(CONCEPTO), concepto_de) or "", cuenta_destino=_primero(texto.valores(CUENTA_DESTINO), digitos_visibles) or "",
        banco_emisor=banco.clave if banco else "", banco_emisor_nombre=banco.nombre if banco else "", banco_emisor_por=por,
    )
    return _faltantes(lectura)


def _sola(texto):
    if len(texto.lineas) != 1 or " " in texto.lineas[0].strip():
        return ""
    clave = clave_de(texto.lineas[0], 10)
    return clave if clave == texto.lineas[0].strip() and re.search(r"[A-Za-z]", clave) else ""


def _ilegible(motivo):
    return Lectura(legible=False, motivo=motivo, faltan=NECESARIOS, preguntas=tuple(PREGUNTAS[c] for c in NECESARIOS))


def _texto_de_pdf(contenido):
    from pypdf import PdfReader

    lector = PdfReader(io.BytesIO(contenido), strict=False)
    if lector.is_encrypted or len(lector.pages) > MAXIMO_PAGINAS:
        return ""
    return "\n".join(p.extract_text() or "" for p in lector.pages)


def _es_imagen(contenido):
    return contenido[:4] in (b"\x89PNG", b"GIF8", b"II*\x00", b"MM\x00*") or contenido[:3] == b"\xff\xd8\xff" or contenido[8:12] == b"WEBP" or contenido[4:8] == b"ftyp"


def leer(contenido, hoy=None):
    if isinstance(contenido, str):
        return leer_texto(contenido, hoy)
    if not contenido:
        return _ilegible("vacio")
    if _es_imagen(contenido):
        return _ilegible("imagen")
    if contenido[:5] != b"%PDF-":
        try:
            return leer_texto(contenido.decode("utf-8"), hoy)
        except UnicodeDecodeError:
            return _ilegible("formato")
    if len(contenido) > MAXIMO_PDF:
        return _ilegible("pdf_grande")
    try:
        texto = _texto_de_pdf(contenido)
    except Exception:
        return _ilegible("pdf_danado")
    lectura = leer_texto(texto, hoy) if texto.strip() else _ilegible("pdf_sin_texto")
    return lectura if lectura.legible else _ilegible(lectura.motivo if lectura.motivo != "vacio" else "pdf_sin_texto")


def completar(lectura, respuestas, hoy=None):
    convertir = {
        "clave_rastreo": lambda v: clave_de(v, 1) or None,
        "fecha": lambda v: fecha_de(v, hoy),
        "monto": monto_de,
        "referencia": lambda v: referencia_de(v) or None,
    }
    cambios = {campo: convertir[campo](str(valor)) for campo, valor in respuestas.items() if campo in convertir}
    cambios = {campo: valor for campo, valor in cambios.items() if valor}
    banco = instituciones.catalogo().por_nombre(respuestas.get("banco_emisor", "")) if respuestas.get("banco_emisor") else None
    if banco:
        cambios.update(banco_emisor=banco.clave, banco_emisor_nombre=banco.nombre, banco_emisor_por="respuesta")
    return _faltantes(replace(lectura, **cambios))


def _cuenta_del_negocio(cuentas, visibles):
    if not cuentas:
        return "", ("sin_cuenta_del_negocio",)
    if not visibles:
        return cuentas[0], ()
    coinciden = [c for c in cuentas if c == visibles or (len(visibles) < 18 and (c.endswith(visibles) or c[:-1].endswith(visibles)))]
    return (coinciden[0], ()) if coinciden else (cuentas[0], ("cuenta_destino_distinta",))


def preparar(lectura, cuentas_negocio):
    cuentas = [c for c in (re.sub(r"\D", "", str(x)) for x in cuentas_negocio) if len(c) == 18 and instituciones.de_clabe(c)]
    cuenta, alertas = _cuenta_del_negocio(cuentas, lectura.cuenta_destino)
    receptor = instituciones.de_clabe(cuenta) if cuenta else None
    if receptor and lectura.banco_emisor == receptor.clave and lectura.banco_emisor_por == "marca":
        lectura = _faltantes(replace(lectura, banco_emisor="", banco_emisor_nombre="", banco_emisor_por=""))
    if receptor and lectura.banco_emisor == receptor.clave:
        alertas += ("mismo_banco",)
    if lectura.faltan or receptor is None:
        return Preparacion(None, lectura.faltan, lectura.preguntas, alertas)
    criterio, valor = (RASTREO, lectura.clave_rastreo) if lectura.clave_rastreo else (REFERENCIA, lectura.referencia)
    consulta = {
        "fecha": lectura.fecha, "criterio": criterio, "valor": valor, "emisor": lectura.banco_emisor,
        "receptor": receptor.clave, "cuenta": cuenta, "monto_centavos": lectura.monto,
    }
    return Preparacion(consulta, (), (), alertas)
