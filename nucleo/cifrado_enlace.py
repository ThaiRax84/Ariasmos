import hashlib
import hmac
import secrets
import struct
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, hpke
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF, HKDFExpand

MAGIA_ENTRADA = b"ARIE"
MAGIA_FOTO = b"ARIF"
MAGIA_ARCHIVO = b"ARIA"
VERSION = 1
GENESIS, DATOS, ALTA, BAJA, CONTROL = 1, 2, 3, 4, 5
TIPOS = (GENESIS, DATOS, ALTA, BAJA, CONTROL)
LARGO_LLAVE = 32
LARGO_ID = 16
LARGO_FIRMA = 64
LARGO_PUB_KEM = 32
LARGO_SOLICITUD_MINIMO = 32 + LARGO_PUB_KEM + 1 + 1 + 32
LARGO_NOMBRE_MAXIMO = 120
LARGO_SOLICITUD_MAXIMO = LARGO_SOLICITUD_MINIMO - 1 + LARGO_NOMBRE_MAXIMO
PREVIO_INICIAL = bytes(32)
NONCE_FIJO = bytes(12)
ENCABEZADO = struct.Struct(">4sBB16sIQ32s16s8s32sII")
ENCABEZADO_FOTO = struct.Struct(">4sB16sIQ32s16s32sQ")
MAXIMO_CUERPO = 16 * 1024 * 1024
ALFABETO = "ABCDEFGHJKMNPQRSTVWXYZ0123456789"
LARGO_CODIGO = 12
SUITE = hpke.Suite(hpke.KEM.X25519, hpke.KDF.HKDF_SHA256, hpke.AEAD.CHACHA20_POLY1305)


class ErrorEntrada(ValueError):
    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Encabezado:
    tipo: int
    negocio: bytes
    epoca: int
    seq: int
    previo: bytes
    equipo: bytes
    esquema: bytes
    sal: bytes
    largo_anexo: int
    largo_cuerpo: int

    def empaquetar(self):
        return ENCABEZADO.pack(MAGIA_ENTRADA, VERSION, self.tipo, self.negocio, self.epoca, self.seq, self.previo, self.equipo, self.esquema, self.sal, self.largo_anexo, self.largo_cuerpo)


def nueva_llave():
    return secrets.token_bytes(LARGO_LLAVE)


def huella(datos):
    return hashlib.sha256(datos).digest()


def _expandir(llave, info, largo=LARGO_LLAVE):
    return HKDFExpand(hashes.SHA256(), largo, info).derive(llave)


def derivar(llave_epoca, negocio, proposito):
    return HKDF(hashes.SHA256(), LARGO_LLAVE, salt=negocio, info=b"aries/v1/" + proposito.encode()).derive(llave_epoca)


class Equipo:
    def __init__(self, semilla):
        if len(semilla) != LARGO_LLAVE:
            raise ValueError("La semilla del equipo debe tener 32 bytes.")
        self.semilla = bytes(semilla)
        self.firma = Ed25519PrivateKey.from_private_bytes(_expandir(semilla, b"aries/v1/equipo/firma"))
        self.kem = _kem_de(semilla, b"aries/v1/equipo/kem")
        self.pub_firma = self.firma.public_key().public_bytes_raw()
        self.pub_kem = pub_kem_de(semilla, b"aries/v1/equipo/kem")
        self.id = id_de(self.pub_firma)


def id_de(pub_firma):
    return huella(b"aries/v1/id|" + pub_firma)[:LARGO_ID]


def _kem_de(semilla, etiqueta):
    return X25519PrivateKey.from_private_bytes(_expandir(semilla, etiqueta + b"/x25519"))


def pub_kem_de(semilla, etiqueta):
    return _kem_de(semilla, etiqueta).public_key().public_bytes_raw()


def _pub_kem(crudo):
    if len(crudo) != LARGO_PUB_KEM:
        raise ErrorEntrada("llave_publica_invalida")
    return X25519PublicKey.from_public_bytes(crudo)


def _cifrar_a(mensaje, pub_kem, info):
    try:
        return SUITE.encrypt(mensaje, _pub_kem(pub_kem), info=info)
    except ValueError as error:
        raise ErrorEntrada("llave_publica_invalida") from error


def envolver(llave, pub_kem, contexto):
    return _cifrar_a(llave, pub_kem, b"aries/v1/envoltura|" + contexto)


def desenvolver(sobre, privado_kem, contexto):
    try:
        return SUITE.decrypt(sobre, privado_kem, info=b"aries/v1/envoltura|" + contexto)
    except (InvalidTag, ValueError) as error:
        raise ErrorEntrada("envoltura_invalida") from error


def contexto_envoltura(negocio, epoca, destinatario):
    return negocio + struct.pack(">I", epoca) + destinatario


def recuperacion_privada(llave_recuperacion):
    return _kem_de(llave_recuperacion, b"aries/v1/recuperacion")


def recuperacion_publica(llave_recuperacion):
    return pub_kem_de(llave_recuperacion, b"aries/v1/recuperacion")


ID_RECUPERACION = b"\xff" * LARGO_ID


def sello_recuperacion(llave_recuperacion, negocio, pub_firma):
    return hmac.new(_expandir(llave_recuperacion, b"aries/v1/recuperacion/sello"), negocio + pub_firma, hashlib.sha256).digest()


def padme(largo):
    if largo < 2:
        return largo
    exponente = largo.bit_length() - 1
    bits_exponente = exponente.bit_length()
    sobrantes = exponente - bits_exponente
    mascara = (1 << sobrantes) - 1
    return (largo + mascara) & ~mascara


def rellenar(claro, minimo=256):
    total = max(minimo, padme(len(claro) + 4))
    return struct.pack(">I", len(claro)) + claro + bytes(total - len(claro) - 4)


def quitar_relleno(relleno):
    if len(relleno) < 4:
        raise ErrorEntrada("relleno_invalido")
    (largo,) = struct.unpack(">I", relleno[:4])
    if largo > len(relleno) - 4 or any(relleno[4 + largo:]):
        raise ErrorEntrada("relleno_invalido")
    return relleno[4:4 + largo]


def _llave_mensaje(llave_epoca, negocio, proposito, sal):
    return _expandir(derivar(llave_epoca, negocio, proposito), b"aries/v1/mensaje|" + sal)


def empaquetar_anexo(envolturas):
    partes = []
    for destinatario, sobre in sorted(envolturas.items()):
        partes.append(destinatario + struct.pack(">H", len(sobre)) + sobre)
    return b"".join(partes)


def leer_anexo(anexo):
    envolturas, i = {}, 0
    while i < len(anexo):
        if i + LARGO_ID + 2 > len(anexo):
            raise ErrorEntrada("anexo_invalido")
        destinatario = anexo[i:i + LARGO_ID]
        (largo,) = struct.unpack(">H", anexo[i + LARGO_ID:i + LARGO_ID + 2])
        i += LARGO_ID + 2
        if i + largo > len(anexo) or destinatario in envolturas:
            raise ErrorEntrada("anexo_invalido")
        envolturas[destinatario] = anexo[i:i + largo]
        i += largo
    return envolturas


def sellar_entrada(tipo, negocio, epoca, llave_epoca, seq, previo, equipo, esquema, claro, envolturas=None, sal=None):
    if tipo not in TIPOS or len(negocio) != LARGO_ID or len(previo) != 32 or len(esquema) != 8:
        raise ValueError("Encabezado inválido.")
    sal = sal if sal is not None else secrets.token_bytes(32)
    anexo = empaquetar_anexo(envolturas or {})
    relleno = rellenar(claro)
    encabezado = Encabezado(tipo, negocio, epoca, seq, previo, equipo.id, esquema, sal, len(anexo), len(relleno) + 16).empaquetar()
    cuerpo = ChaCha20Poly1305(_llave_mensaje(llave_epoca, negocio, "entrada", sal)).encrypt(NONCE_FIJO, relleno, encabezado + anexo)
    firmado = encabezado + anexo + cuerpo
    return firmado + equipo.firma.sign(b"aries/v1/entrada|" + firmado)


def leer_encabezado(entrada):
    if len(entrada) < ENCABEZADO.size + 16 + LARGO_FIRMA:
        raise ErrorEntrada("entrada_corta")
    magia, version, tipo, negocio, epoca, seq, previo, equipo, esquema, sal, largo_anexo, largo_cuerpo = ENCABEZADO.unpack_from(entrada)
    if magia != MAGIA_ENTRADA or version != VERSION or tipo not in TIPOS:
        raise ErrorEntrada("formato_desconocido")
    if largo_cuerpo < 16 or largo_cuerpo > MAXIMO_CUERPO or ENCABEZADO.size + largo_anexo + largo_cuerpo + LARGO_FIRMA != len(entrada):
        raise ErrorEntrada("largo_invalido")
    return Encabezado(tipo, negocio, epoca, seq, previo, equipo, esquema, sal, largo_anexo, largo_cuerpo)


def abrir_entrada(entrada, negocio, seq, previo, pub_firma_de, llave_de_epoca, esquema=None):
    enc = leer_encabezado(entrada)
    if enc.negocio != negocio:
        raise ErrorEntrada("otro_negocio")
    if enc.seq != seq:
        raise ErrorEntrada("secuencia")
    if enc.previo != previo:
        raise ErrorEntrada("cadena_rota")
    pub = pub_firma_de(enc.equipo, enc.seq)
    if pub is None:
        raise ErrorEntrada("equipo_no_autorizado")
    firmado, firma = entrada[:-LARGO_FIRMA], entrada[-LARGO_FIRMA:]
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(firma, b"aries/v1/entrada|" + firmado)
    except InvalidSignature as error:
        raise ErrorEntrada("firma_invalida") from error
    if esquema is not None and enc.tipo == DATOS and enc.esquema != esquema:
        raise ErrorEntrada("esquema_distinto")
    inicio_cuerpo = ENCABEZADO.size + enc.largo_anexo
    envolturas = leer_anexo(firmado[ENCABEZADO.size:inicio_cuerpo])
    llave = llave_de_epoca(enc.epoca, envolturas)
    if llave is None:
        raise ErrorEntrada("epoca_desconocida")
    try:
        relleno = ChaCha20Poly1305(_llave_mensaje(llave, negocio, "entrada", enc.sal)).decrypt(NONCE_FIJO, firmado[inicio_cuerpo:], firmado[:inicio_cuerpo])
    except InvalidTag as error:
        raise ErrorEntrada("cifrado_alterado") from error
    return enc, envolturas, quitar_relleno(relleno)


def cifrar_foto(llave_epoca, negocio, epoca, seq, cabeza, equipo, datos, sal=None):
    sal = sal if sal is not None else secrets.token_bytes(32)
    relleno = rellenar(datos, minimo=4096)
    encabezado = ENCABEZADO_FOTO.pack(MAGIA_FOTO, VERSION, negocio, epoca, seq, cabeza, equipo.id, sal, len(relleno) + 16)
    cuerpo = ChaCha20Poly1305(_llave_mensaje(llave_epoca, negocio, "foto", sal)).encrypt(NONCE_FIJO, relleno, encabezado)
    return encabezado + cuerpo + equipo.firma.sign(b"aries/v1/foto|" + encabezado + cuerpo)


def abrir_foto(foto, negocio, pub_firma_de, llave_de_epoca, seq, cabeza):
    if len(foto) < ENCABEZADO_FOTO.size + 16 + LARGO_FIRMA:
        raise ErrorEntrada("foto_corta")
    magia, version, f_negocio, epoca, f_seq, f_cabeza, equipo, sal, largo = ENCABEZADO_FOTO.unpack_from(foto)
    if magia != MAGIA_FOTO or version != VERSION or ENCABEZADO_FOTO.size + largo + LARGO_FIRMA != len(foto):
        raise ErrorEntrada("formato_desconocido")
    if f_negocio != negocio or f_seq != seq or f_cabeza != cabeza:
        raise ErrorEntrada("foto_no_corresponde")
    pub = pub_firma_de(equipo, f_seq)
    if pub is None:
        raise ErrorEntrada("equipo_no_autorizado")
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(foto[-LARGO_FIRMA:], b"aries/v1/foto|" + foto[:-LARGO_FIRMA])
    except InvalidSignature as error:
        raise ErrorEntrada("firma_invalida") from error
    llave = llave_de_epoca(epoca, {})
    if llave is None:
        raise ErrorEntrada("epoca_desconocida")
    try:
        relleno = ChaCha20Poly1305(_llave_mensaje(llave, negocio, "foto", sal)).decrypt(NONCE_FIJO, foto[ENCABEZADO_FOTO.size:-LARGO_FIRMA], foto[:ENCABEZADO_FOTO.size])
    except InvalidTag as error:
        raise ErrorEntrada("cifrado_alterado") from error
    return quitar_relleno(relleno)


def id_archivo(llave_epoca, negocio, contenido):
    return hmac.new(derivar(llave_epoca, negocio, "id-archivo"), contenido, hashlib.sha256).digest()


def cifrar_archivo(llave_epoca, negocio, epoca, contenido):
    identificador = id_archivo(llave_epoca, negocio, contenido)
    encabezado = MAGIA_ARCHIVO + struct.pack(">BI", VERSION, epoca) + identificador
    cuerpo = ChaCha20Poly1305(_llave_mensaje(llave_epoca, negocio, "archivo", identificador)).encrypt(NONCE_FIJO, rellenar(contenido), encabezado)
    return identificador, encabezado + cuerpo


def abrir_archivo(llave_de_epoca, negocio, identificador, sobre):
    if len(sobre) < 41 + 16 or sobre[:4] != MAGIA_ARCHIVO or sobre[9:41] != identificador:
        raise ErrorEntrada("formato_desconocido")
    version, epoca = struct.unpack(">BI", sobre[4:9])
    llave = llave_de_epoca(epoca, {})
    if version != VERSION or llave is None:
        raise ErrorEntrada("epoca_desconocida")
    try:
        contenido = quitar_relleno(ChaCha20Poly1305(_llave_mensaje(llave, negocio, "archivo", identificador)).decrypt(NONCE_FIJO, sobre[41:], sobre[:41]))
    except InvalidTag as error:
        raise ErrorEntrada("cifrado_alterado") from error
    if not hmac.compare_digest(id_archivo(llave, negocio, contenido), identificador):
        raise ErrorEntrada("archivo_no_corresponde")
    return contenido


def nuevo_codigo():
    return "".join(secrets.choice(ALFABETO) for _ in range(LARGO_CODIGO))


def normalizar_codigo(texto):
    limpio = "".join(c for c in str(texto).upper() if c.isalnum()).replace("O", "0").replace("I", "1").replace("L", "1").replace("U", "V")
    if len(limpio) != LARGO_CODIGO or any(c not in ALFABETO for c in limpio):
        raise ErrorEntrada("codigo_invalido")
    return limpio


def _llave_codigo(codigo, proposito):
    return HKDF(hashes.SHA256(), LARGO_LLAVE, salt=b"aries/v1/enlace", info=proposito).derive(normalizar_codigo(codigo).encode())


def buzon_de(codigo):
    return _llave_codigo(codigo, b"buzon")[:LARGO_ID]


def _etiqueta_solicitud(codigo, cuerpo):
    return hmac.new(_llave_codigo(codigo, b"solicitud"), b"aries/v1/enlace/1|" + cuerpo, hashlib.sha256).digest()


def solicitud_enlace(codigo, equipo, nombre):
    texto = nombre.encode("utf-8")
    if not 1 <= len(texto) <= LARGO_NOMBRE_MAXIMO:
        raise ErrorEntrada("solicitud_invalida")
    cuerpo = equipo.pub_firma + equipo.pub_kem + bytes([len(texto)]) + texto
    return cuerpo + _etiqueta_solicitud(codigo, cuerpo)


def verificar_solicitud(codigo, solicitud):
    if not LARGO_SOLICITUD_MINIMO <= len(solicitud) <= LARGO_SOLICITUD_MAXIMO:
        raise ErrorEntrada("solicitud_invalida")
    cuerpo, etiqueta = solicitud[:-32], solicitud[-32:]
    if not hmac.compare_digest(etiqueta, _etiqueta_solicitud(codigo, cuerpo)):
        raise ErrorEntrada("codigo_no_coincide")
    largo = cuerpo[64]
    try:
        nombre = cuerpo[65:].decode("utf-8")
    except UnicodeDecodeError as error:
        raise ErrorEntrada("solicitud_invalida") from error
    if largo != len(cuerpo) - 65:
        raise ErrorEntrada("solicitud_invalida")
    return cuerpo[:32], cuerpo[32:64], nombre


def _info_respuesta(codigo, solicitud):
    return b"aries/v1/enlace/2|" + _llave_codigo(codigo, b"respuesta") + huella(solicitud)


def respuesta_enlace(codigo, solicitud, paquete):
    _, pub_kem, _ = verificar_solicitud(codigo, solicitud)
    return _cifrar_a(paquete, pub_kem, _info_respuesta(codigo, solicitud))


def abrir_respuesta(codigo, solicitud, respuesta, equipo):
    try:
        return SUITE.decrypt(respuesta, equipo.kem, info=_info_respuesta(codigo, solicitud))
    except (InvalidTag, ValueError) as error:
        raise ErrorEntrada("respuesta_invalida") from error


def huella_corta(seq, cabeza):
    numero = int.from_bytes(huella(struct.pack(">Q", seq) + cabeza)[:5], "big")
    letras = "".join(ALFABETO[(numero >> (5 * i)) & 31] for i in range(8))
    return f"{seq}-{letras[:4]}-{letras[4:]}"


def abrir_genesis_sin_firma(entrada, negocio, llave_de_epoca):
    # Solo para recuperación: la llave pública del firmante viene dentro y quien llama la autentica con la hoja.
    enc = leer_encabezado(entrada)
    if enc.tipo != GENESIS or enc.seq != 1 or enc.negocio != negocio or enc.previo != PREVIO_INICIAL:
        raise ErrorEntrada("genesis_invalido")
    inicio = ENCABEZADO.size + enc.largo_anexo
    llave = llave_de_epoca(enc.epoca, leer_anexo(entrada[ENCABEZADO.size:inicio]))
    if llave is None:
        raise ErrorEntrada("epoca_desconocida")
    try:
        relleno = ChaCha20Poly1305(_llave_mensaje(llave, negocio, "entrada", enc.sal)).decrypt(NONCE_FIJO, entrada[inicio:-LARGO_FIRMA], entrada[:inicio])
    except InvalidTag as error:
        raise ErrorEntrada("cifrado_alterado") from error
    return enc, quitar_relleno(relleno)
