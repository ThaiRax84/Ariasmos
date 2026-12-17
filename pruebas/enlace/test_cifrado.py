import decimal
import datetime
import json
import os
import random
import struct

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from nucleo import cifrado_enlace as cripto

SEMILLA = 20261217
VECTORES = os.path.join(os.path.dirname(__file__), "vectores.json")


def test_rfc8439_chacha20_poly1305():
    llave = bytes.fromhex("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f")
    claro = b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."
    sellado = ChaCha20Poly1305(llave).encrypt(bytes.fromhex("070000004041424344454647"), claro, bytes.fromhex("50515253c0c1c2c3c4c5c6c7"))
    assert sellado.hex() == (
        "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d63dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b3692ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc3ff4def08e4b7a9de576d26586cec64b6116"
        "1ae10b594f09e26a7e902ecbd0600691"
    )


def test_rfc5869_hkdf_caso_1():
    okm = HKDF(hashes.SHA256(), 42, salt=bytes.fromhex("000102030405060708090a0b0c"), info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9")).derive(bytes.fromhex("0b" * 22))
    assert okm.hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"


def test_rfc8032_ed25519_prueba_1():
    llave = Ed25519PrivateKey.from_private_bytes(bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"))
    assert llave.public_key().public_bytes_raw().hex() == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    assert llave.sign(b"").hex() == "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"


def test_rfc7748_x25519():
    alicia = X25519PrivateKey.from_private_bytes(bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"))
    beto = bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
    assert alicia.public_key().public_bytes_raw().hex() == "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
    assert alicia.exchange(X25519PublicKey.from_public_bytes(beto)).hex() == "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"


class Cadena:
    def __init__(self, equipos, azar):
        self.negocio = azar.randbytes(16)
        self.llave = azar.randbytes(32)
        self.equipos = equipos
        self.entradas = []
        self.previo = cripto.PREVIO_INICIAL

    def agregar(self, equipo, claro, sal=None):
        entrada = cripto.sellar_entrada(cripto.DATOS, self.negocio, 1, self.llave, len(self.entradas) + 1, self.previo, equipo, bytes(8), claro, sal=sal)
        self.entradas.append(entrada)
        self.previo = cripto.huella(entrada)
        return entrada

    def pub(self, equipo_id, seq):
        return next((e.pub_firma for e in self.equipos if e.id == equipo_id), None)

    def llave_de(self, epoca, envolturas):
        return self.llave if epoca == 1 else None

    def verificar(self, entradas):
        previo, claros = cripto.PREVIO_INICIAL, []
        for seq, entrada in enumerate(entradas, start=1):
            _, _, claro = cripto.abrir_entrada(entrada, self.negocio, seq, previo, self.pub, self.llave_de, bytes(8))
            claros.append(claro)
            previo = cripto.huella(entrada)
        return claros


@pytest.fixture
def cadena():
    azar = random.Random(SEMILLA)
    equipos = [cripto.Equipo(azar.randbytes(32)) for _ in range(3)]
    c = Cadena(equipos, azar)
    for i in range(30):
        c.agregar(equipos[i % 3], azar.randbytes(azar.randrange(0, 3000)))
    return c, azar


def test_ida_y_vuelta(cadena):
    c, azar = cadena
    azar2 = random.Random(SEMILLA)
    [azar2.randbytes(32) for _ in range(3)], azar2.randbytes(16), azar2.randbytes(32)
    esperados = [azar2.randbytes(azar2.randrange(0, 3000)) for _ in range(30)]
    assert c.verificar(c.entradas) == esperados


def test_cualquier_bit_alterado_se_detecta(cadena):
    c, _ = cadena
    entrada = c.entradas[0]
    for posicion in range(len(entrada)):
        for bit in (0, 7):
            alterada = bytearray(entrada)
            alterada[posicion] ^= 1 << bit
            with pytest.raises(cripto.ErrorEntrada):
                c.verificar([bytes(alterada)])


@pytest.mark.parametrize("ataque", ["reordenar", "repetir", "omitir", "retroceder_y_reemplazar", "otro_negocio", "equipo_ajeno"])
def test_ataques_de_central_a_la_cadena(cadena, ataque):
    c, azar = cadena
    entradas = list(c.entradas)
    if ataque == "reordenar":
        entradas[10], entradas[11] = entradas[11], entradas[10]
    elif ataque == "repetir":
        entradas.insert(11, entradas[10])
    elif ataque == "omitir":
        del entradas[10]
    elif ataque == "retroceder_y_reemplazar":
        otra = Cadena(c.equipos, azar)
        otra.negocio, otra.llave = c.negocio, c.llave
        for entrada in entradas[:10]:
            otra.entradas.append(entrada)
            otra.previo = cripto.huella(entrada)
        otra.agregar(c.equipos[0], b"inventada")
        assert c.verificar(otra.entradas)
        assert cripto.huella_corta(11, cripto.huella(otra.entradas[10])) != cripto.huella_corta(11, cripto.huella(entradas[10]))
        entradas = otra.entradas + entradas[11:]
    elif ataque == "otro_negocio":
        c.negocio = bytes(16)
    elif ataque == "equipo_ajeno":
        intruso = cripto.Equipo(azar.randbytes(32))
        entradas[10] = cripto.sellar_entrada(cripto.DATOS, c.negocio, 1, c.llave, 11, cripto.huella(entradas[9]), intruso, bytes(8), b"x")
    with pytest.raises(cripto.ErrorEntrada):
        c.verificar(entradas)


def test_esquema_distinto_se_rechaza(cadena):
    c, _ = cadena
    with pytest.raises(cripto.ErrorEntrada, match="esquema_distinto"):
        cripto.abrir_entrada(c.entradas[0], c.negocio, 1, cripto.PREVIO_INICIAL, c.pub, c.llave_de, b"\x01" * 8)


def test_entradas_hostiles_solo_dan_error_entrada(cadena):
    c, azar = cadena
    plantilla = c.entradas[0]
    for _ in range(3000):
        modo = azar.randrange(3)
        if modo == 0:
            dato = azar.randbytes(azar.randrange(0, 400))
        elif modo == 1:
            dato = bytearray(plantilla)
            for posicion in azar.sample(range(len(dato)), azar.randrange(1, 8)):
                dato[posicion] ^= azar.randrange(1, 256)
            dato = bytes(dato)
        else:
            dato = plantilla[: azar.randrange(len(plantilla))]
        with pytest.raises(cripto.ErrorEntrada):
            c.verificar([dato])
    gigante = bytearray(plantilla)
    struct.pack_into(">I", gigante, cripto.ENCABEZADO.size - 4, 2**32 - 1)
    with pytest.raises(cripto.ErrorEntrada, match="largo_invalido"):
        cripto.leer_encabezado(bytes(gigante))


def test_llave_por_entrada_nunca_se_repite():
    azar = random.Random(SEMILLA)
    llave, negocio = azar.randbytes(32), azar.randbytes(16)
    sales = {os.urandom(32) for _ in range(20000)}
    assert len(sales) == 20000
    derivadas = {cripto._llave_mensaje(llave, negocio, "entrada", s) for s in list(sales)[:5000]}
    assert len(derivadas) == 5000


def test_proposito_separa_llaves():
    llave, negocio = bytes(32), bytes(16)
    propositos = ("entrada", "foto", "archivo", "id-archivo")
    assert len({cripto.derivar(llave, negocio, p) for p in propositos}) == len(propositos)
    assert cripto.derivar(llave, negocio, "entrada") != cripto.derivar(llave, b"\x01" * 16, "entrada")


def _padme_por_definicion(largo):
    exponente = 0
    while (1 << (exponente + 1)) <= largo:
        exponente += 1
    bits = len(bin(exponente)) - 2
    paso = 2 ** max(exponente - bits, 0)
    return -(-largo // paso) * paso


def test_padme_contra_definicion_y_cota():
    for largo in range(2, 200000):
        relleno = cripto.padme(largo)
        assert relleno == _padme_por_definicion(largo)
        assert largo <= relleno <= largo * 1.12 + 1
    tamanos = {cripto.padme(n) for n in range(1024, 65537)}
    assert len(tamanos) < 300


def test_relleno_ida_y_vuelta_y_rechazo():
    azar = random.Random(SEMILLA)
    for _ in range(500):
        claro = azar.randbytes(azar.randrange(0, 5000))
        assert cripto.quitar_relleno(cripto.rellenar(claro)) == claro
    malo = bytearray(cripto.rellenar(b"abc"))
    malo[-1] = 1
    with pytest.raises(cripto.ErrorEntrada):
        cripto.quitar_relleno(bytes(malo))


def test_enlace_con_codigo_correcto():
    nuevo = cripto.Equipo(os.urandom(32))
    codigo = cripto.nuevo_codigo()
    solicitud = cripto.solicitud_enlace(codigo, nuevo, "Caja ñandú")
    assert cripto.verificar_solicitud(codigo.lower(), solicitud) == (nuevo.pub_firma, nuevo.pub_kem, "Caja ñandú")
    respuesta = cripto.respuesta_enlace(codigo, solicitud, b"paquete")
    assert cripto.abrir_respuesta(codigo, solicitud, respuesta, nuevo) == b"paquete"


def test_enlace_resiste_a_central_en_medio():
    nuevo, central = cripto.Equipo(os.urandom(32)), cripto.Equipo(os.urandom(32))
    codigo = cripto.nuevo_codigo()
    otro = cripto.nuevo_codigo()
    with pytest.raises(cripto.ErrorEntrada, match="codigo_no_coincide"):
        cripto.verificar_solicitud(codigo, cripto.solicitud_enlace(otro, central, "Otra"))
    legitima = cripto.solicitud_enlace(codigo, nuevo, "Caja")
    cambiada = central.pub_firma + central.pub_kem + legitima[64:]
    with pytest.raises(cripto.ErrorEntrada, match="codigo_no_coincide"):
        cripto.verificar_solicitud(codigo, cambiada)
    falsa = cripto.respuesta_enlace(otro, cripto.solicitud_enlace(otro, nuevo, "Caja"), b"paquete falso")
    with pytest.raises(cripto.ErrorEntrada, match="respuesta_invalida"):
        cripto.abrir_respuesta(codigo, legitima, falsa, nuevo)
    buena = bytearray(cripto.respuesta_enlace(codigo, legitima, b"paquete"))
    buena[-1] ^= 1
    with pytest.raises(cripto.ErrorEntrada, match="respuesta_invalida"):
        cripto.abrir_respuesta(codigo, legitima, bytes(buena), nuevo)


def test_codigo_tolera_confusiones_de_captura():
    codigo = cripto.nuevo_codigo()
    escrito = "-".join(codigo[i:i + 4] for i in range(0, 12, 4)).lower().replace("0", "o").replace("1", "l")
    assert cripto.buzon_de(escrito) == cripto.buzon_de(codigo)
    with pytest.raises(cripto.ErrorEntrada):
        cripto.normalizar_codigo(codigo[:-1])


def test_envoltura_y_recuperacion():
    hoja = os.urandom(32)
    llave = os.urandom(32)
    contexto = cripto.contexto_envoltura(bytes(16), 2, cripto.ID_RECUPERACION)
    sobre = cripto.envolver(llave, cripto.recuperacion_publica(hoja), contexto)
    assert cripto.desenvolver(sobre, cripto.recuperacion_privada(hoja), contexto) == llave
    with pytest.raises(cripto.ErrorEntrada):
        cripto.desenvolver(sobre, cripto.recuperacion_privada(os.urandom(32)), contexto)
    with pytest.raises(cripto.ErrorEntrada):
        cripto.desenvolver(sobre, cripto.recuperacion_privada(hoja), cripto.contexto_envoltura(bytes(16), 3, cripto.ID_RECUPERACION))


def test_foto_y_archivo(cadena):
    c, azar = cadena
    datos = azar.randbytes(50000)
    foto = cripto.cifrar_foto(c.llave, c.negocio, 1, 30, c.previo, c.equipos[0], datos)
    assert cripto.abrir_foto(foto, c.negocio, c.pub, c.llave_de, 30, c.previo) == datos
    with pytest.raises(cripto.ErrorEntrada, match="foto_no_corresponde"):
        cripto.abrir_foto(foto, c.negocio, c.pub, c.llave_de, 29, c.previo)
    alterada = bytearray(foto)
    alterada[200] ^= 4
    with pytest.raises(cripto.ErrorEntrada):
        cripto.abrir_foto(bytes(alterada), c.negocio, c.pub, c.llave_de, 30, c.previo)
    identificador, sobre = cripto.cifrar_archivo(c.llave, c.negocio, 1, b"%PDF-1.7 comprobante")
    assert cripto.abrir_archivo(c.llave_de, c.negocio, identificador, sobre) == b"%PDF-1.7 comprobante"
    otro_id, otro = cripto.cifrar_archivo(c.llave, c.negocio, 1, b"otro")
    with pytest.raises(cripto.ErrorEntrada):
        cripto.abrir_archivo(c.llave_de, c.negocio, identificador, otro)


def _entrada_vector():
    azar = random.Random(SEMILLA)
    equipo = cripto.Equipo(azar.randbytes(32))
    return equipo, cripto.sellar_entrada(cripto.DATOS, azar.randbytes(16), 1, azar.randbytes(32), 7, azar.randbytes(32), equipo, azar.randbytes(8), b"vector de prueba", sal=azar.randbytes(32))


def test_vector_fijo():
    equipo, entrada = _entrada_vector()
    if not os.path.exists(VECTORES):
        with open(VECTORES, "w") as archivo:
            json.dump({"semilla": SEMILLA, "pub_firma": equipo.pub_firma.hex(), "entrada": entrada.hex(), "huella": cripto.huella(entrada).hex()}, archivo, indent=1)
    with open(VECTORES) as archivo:
        vector = json.load(archivo)
    assert entrada.hex() == vector["entrada"] and equipo.pub_firma.hex() == vector["pub_firma"]


def test_solicitud_con_largo_fuera_de_rango_o_nombre_invalido():
    nuevo = cripto.Equipo(os.urandom(32))
    codigo = cripto.nuevo_codigo()
    for nombre in ("", "x" * 121):
        with pytest.raises(cripto.ErrorEntrada, match="solicitud_invalida"):
            cripto.solicitud_enlace(codigo, nuevo, nombre)
    solicitud = cripto.solicitud_enlace(codigo, nuevo, "Caja")
    for recortada in (solicitud[:-1], solicitud + b"x", solicitud[:90], b""):
        with pytest.raises(cripto.ErrorEntrada):
            cripto.verificar_solicitud(codigo, recortada)


def test_llave_publica_invalida_no_rompe_la_envoltura():
    with pytest.raises(cripto.ErrorEntrada, match="llave_publica_invalida"):
        cripto.envolver(os.urandom(32), bytes(32), b"c")
    with pytest.raises(cripto.ErrorEntrada, match="llave_publica_invalida"):
        cripto.envolver(os.urandom(32), b"corta", b"c")
