"""Ataques 1 a 7 del contrato 1.2.0 (fase 1): lo que vive en equipos instalados o en datos firmados no cambia de nombre.

Pasan hoy sobre origin/main y deben seguir pasando después del cambio a «Aries».
"""
import json
import re
import secrets
import struct
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.urls import reverse

from pruebas.conftest import cliente, nuevo_usuario
from selladas.licencia_autenticador.ayudas import crudos

from .ayudas import carga_licencia, vencer_licencia

RAIZ = Path(__file__).resolve().parents[2]
INSTALACION = RAIZ / "instalacion"


def leer(ruta):
    return (RAIZ / ruta).read_text(encoding="utf-8-sig")


# ---------------------------------------------------------------- 1


@pytest.mark.django_db
def test_1_licencia_con_producto_ariasmos_sigue_valida_y_con_aries_se_rechaza(central):
    from licencias import reloj, servicios

    from nucleo import licencia

    huella = servicios.instalacion().huella
    crudas = crudos(central)
    vieja = licencia.firmar(carga_licencia(huella, "ariasmos", reloj.ahora()), central)
    assert licencia.abrir(vieja, [crudas], "licencia")["producto"] == "ariasmos"
    for producto in ("aries", "Aries", "ARIES", "ARIASMOS", "logariasmoús"):
        otra = licencia.firmar(carga_licencia(huella, producto, reloj.ahora()), central)
        with pytest.raises(licencia.LicenciaInvalida) as error:
            licencia.abrir(otra, [crudas], "licencia")
        assert error.value.motivo == "campos", producto
        with pytest.raises(licencia.LicenciaInvalida):
            servicios.instalar(otra)
    assert servicios.situacion().estado == "por_activar"
    assert servicios.instalar(vieja).estado == "vigente"
    ajena = licencia.firmar(carga_licencia(huella, "ariasmos", reloj.ahora()), Ed25519PrivateKey.generate())
    with pytest.raises(licencia.LicenciaInvalida):
        licencia.abrir(ajena, [crudas], "licencia")


# ---------------------------------------------------------------- 2

MAGIA_VIEJA = b"ARIASMOS-SOBRE\x01"


def sobre_de_antes(claro, clave):
    """Sobre armado byte a byte con el formato de origin/main (marca ARIASMOS-SOBRE), sin usar nucleo.sobre."""
    prefijo = secrets.token_bytes(8)
    salida = bytearray(MAGIA_VIEJA + prefijo)
    trozos = [claro[i:i + 1000] for i in range(0, len(claro), 1000)] or [b""]
    for indice, trozo in enumerate(trozos):
        final = indice == len(trozos) - 1
        asociado = MAGIA_VIEJA + struct.pack(">I", indice) + (b"F" if final else b"M")
        sellado = AESGCM(clave).encrypt(prefijo + struct.pack(">I", indice), trozo, asociado)
        salida += struct.pack(">I", len(sellado)) + sellado
    return bytes(salida)


def test_2_un_sobre_cifrado_con_la_marca_vieja_se_sigue_abriendo_y_los_nuevos_la_conservan():
    import io

    from nucleo import sobre

    clave = sobre.nueva_clave()
    claro = b"respaldo de prueba " * 300
    destino = io.BytesIO()
    sobre.descifrar(io.BytesIO(sobre_de_antes(claro, clave)), destino, clave, trozo_maximo=1016)
    assert destino.getvalue() == claro
    nuevo = io.BytesIO()
    sobre.cifrar(io.BytesIO(claro), nuevo, clave)
    assert nuevo.getvalue().startswith(MAGIA_VIEJA), "Los sobres nuevos ya no llevan la marca que leen las instalaciones de antes"
    recuperado = io.BytesIO()
    sobre.descifrar(io.BytesIO(nuevo.getvalue()), recuperado, clave)
    assert recuperado.getvalue() == claro
    with pytest.raises(sobre.ErrorSobre):
        sobre.descifrar(io.BytesIO(b"ARIES-SOBRE\x01" + sobre_de_antes(claro, clave)[len(MAGIA_VIEJA):]), io.BytesIO(), clave)


# ---------------------------------------------------------------- 3

CONEXION_DE_ANTES = '{"producto": "ariasmos", "formato": 1, "direccion": "caja-01", "puerto": 8443, "huella": "' + "AB" * 32 + '"}\n'


def patron_del_instalador():
    texto = leer("instalacion/herramientas/conexion.ps1")
    encontrado = re.search(r"^\$Formato = '(.+)'\s*$", texto, re.M)
    assert encontrado, "conexion.ps1 ya no define $Formato"
    return re.compile(encontrado.group(1))


def test_3_archivo_de_conexion_con_producto_ariasmos_sigue_valido(personas, tmp_path, settings, monkeypatch):
    from proyecto import certificado, equipo

    monkeypatch.setattr(equipo, "direcciones_locales", lambda: ["192.168.10.5"])
    settings.ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1", "caja-01"]
    carpeta = tmp_path / "caddy"
    objeto = certificado.generar("caja-01", carpeta / "servidor.crt", carpeta / "servidor.key")
    publico = tmp_path / "certificado" / "ariasmos-servidor.crt"
    publico.parent.mkdir()
    publico.write_bytes((carpeta / "servidor.crt").read_bytes())
    settings.CERTIFICADO_SERVIDOR = str(publico)
    settings.PUERTO_HTTPS = 8443

    respuesta = cliente(personas["sup"]).post(reverse("conectar_archivo"), {"direccion": "caja-01"})
    assert respuesta.status_code == 200 and 'filename="ariasmos-conexion.json"' in respuesta["Content-Disposition"].replace("'", '"')
    datos = json.loads(respuesta.content)
    assert datos == {"producto": "ariasmos", "formato": 1, "direccion": "caja-01", "puerto": 8443, "huella": certificado.huella(objeto)}

    # El instalador (PowerShell) acepta el archivo nuevo y uno generado antes del cambio; uno con «aries» no.
    patron = patron_del_instalador()
    assert patron.fullmatch(respuesta.content.decode("ascii")) and patron.fullmatch(CONEXION_DE_ANTES)
    assert not patron.fullmatch(CONEXION_DE_ANTES.replace('"ariasmos"', '"aries"'))

    # C#: la ventana compara el producto con la constante y busca el archivo en la misma carpeta de siempre.
    conexion_cs = leer("escritorio/Nucleo/Conexion.cs")
    assert 'public const string Producto = "ariasmos";' in conexion_cs
    assert 'if (Cadena(objeto, "producto") != Producto)' in conexion_cs
    assert '"Ariasmos", "conexion.json"' in leer("escritorio/Ariasmos/Programa.cs")
    assert "ExpandConstant('{commonappdata}\\Ariasmos\\conexion.json')" in leer("instalacion/ariasmos.iss")


# ---------------------------------------------------------------- 4

VIEJO = "ariasmos-20261206-020000.respaldo"


@pytest.mark.django_db(transaction=True)
def test_4_respaldo_con_nombre_ariasmos_se_lista_cuenta_y_restaura(personas, tmp_path, settings):
    from cobros import libro
    from cobros.models import Pago
    from configuracion.models import Negocio
    from respaldos import servicios
    from respaldos.models import Respaldo
    from respaldos.restauracion import restaurar

    from nucleo import sobre
    from pruebas.libro_ayudas import preparar_conceptos, titular_activo

    preparar_conceptos()
    libro.registrar_pago(titular_activo(personas["op"], personas["sup"], "Ana"), 60000, Pago.BANCO, personas["dir"])
    carpeta = tmp_path / "respaldos"
    Negocio.objects.filter(pk=1).update(carpeta_respaldo=str(carpeta))
    registro = servicios.respaldar(personas["dir"])
    assert registro.resultado == Respaldo.CORRECTO, registro.mensaje
    assert re.fullmatch(r"ariasmos-\d{8}-\d{6}\.respaldo", registro.archivo), registro.archivo
    assert servicios.nombre_archivo(datetime(2026, 12, 6, 2, 0, 0)) == VIEJO
    for archivo in list(carpeta.iterdir()):
        archivo.rename(carpeta / VIEJO)

    # Se lista: es el último respaldo y la prueba automática lo encuentra; otro prefijo no cuenta.
    (carpeta / "aries-20261231-020000.respaldo").write_bytes(b"no es de este sistema")
    assert servicios.ultimo_archivo(carpeta).name == VIEJO
    prueba = servicios.probar(personas["dir"])
    assert prueba.resultado == Respaldo.CORRECTO and prueba.archivo == VIEJO, prueba.mensaje

    # Se cuenta: la retención los toma en cuenta (borra los que sobran) y no toca lo que no es suyo.
    for dia in range(1, 31):
        (carpeta / f"ariasmos-202610{dia:02d}-020000.respaldo").write_bytes(b"x")
    for dia in range(1, 31):
        (carpeta / f"ariasmos-202611{dia:02d}-020000.respaldo").write_bytes(b"x")
    antes = sorted(p.name for p in carpeta.iterdir() if p.name.startswith("ariasmos-"))
    borrados = servicios.retener(carpeta)
    quedan = sorted(p.name for p in carpeta.iterdir() if p.name.startswith("ariasmos-"))
    assert borrados > 0 and len(quedan) == len(antes) - borrados
    assert VIEJO in quedan and (carpeta / "aries-20261231-020000.respaldo").exists()

    # Se restaura.
    resultado = restaurar(carpeta / VIEJO, sobre.clave_a_texto(bytes(settings.CLAVE_RESPALDO)), destino=tmp_path / "equipo-nuevo" / "instancia")
    assert resultado["conteos"]["pagos"] == 1 and (tmp_path / "equipo-nuevo" / "instancia" / "cobro.sqlite3").exists()


# ---------------------------------------------------------------- 5


@pytest.mark.django_db
def test_5_la_cookie_ariasmos_recordado_conserva_nombre_y_efecto(roles):
    from pruebas.conftest import equipo_aprobado
    from selladas.licencia_autenticador.ayudas import (
        entrar,
        entro_sin_codigo,
        pidio_codigo,
        poner_dias,
        recordado_funciona,
        recordar_equipo,
        salir,
    )

    ana = nuevo_usuario("ana", roles["Operación"], con_totp=True)
    poner_dias(30)
    credencial = equipo_aprobado()
    c = cliente(credencial=credencial)
    valor, respuesta = recordar_equipo(c, ana)
    assert "ariasmos_recordado" in respuesta.cookies and not [n for n in respuesta.cookies if "recordado" in n and n != "ariasmos_recordado"]
    recordado_funciona(c, ana)

    sin = cliente(credencial=credencial)
    assert pidio_codigo(entrar(sin, ana), sin), "Sin la cookie se saltó el código"
    renombrada = cliente(credencial=credencial)
    renombrada.cookies["aries_recordado"] = valor
    assert pidio_codigo(entrar(renombrada, ana), renombrada), "La cookie con otro nombre tuvo efecto"
    misma = cliente(credencial=credencial)
    misma.cookies["ariasmos_recordado"] = valor
    assert entro_sin_codigo(entrar(misma, ana), misma)
    salir(misma)


def test_5_las_cabeceras_x_ariasmos_conservan_nombre_y_efecto(personas, central, monkeypatch):
    import time

    # X-Ariasmos-Vivo: la recarga en vivo no cuenta como actividad; con otro nombre sí cuenta.
    c = cliente(personas["op"])
    c.get(reverse("inicio"))
    sesion = c.session
    sesion["ultima_actividad"] = time.time() - 60
    sesion.save()
    marca = c.session["ultima_actividad"]
    c.get(reverse("inicio"), HTTP_X_ARIASMOS_VIVO="1")
    assert c.session["ultima_actividad"] == marca
    c.get(reverse("inicio"), HTTP_X_ARIES_VIVO="1")
    assert c.session["ultima_actividad"] > marca

    # X-Ariasmos-Fragmento: devuelve solo el pedazo; con otro nombre, la página completa.
    direccion = cliente(personas["dir"])
    pedazo = direccion.post(reverse("mensajes:prueba"), {}, HTTP_X_ARIASMOS_FRAGMENTO="1")
    completa = direccion.post(reverse("mensajes:prueba"), {}, HTTP_X_ARIES_FRAGMENTO="1")
    assert pedazo.status_code == completa.status_code == 200
    assert "<html" not in pedazo.content.decode() and "<html" in completa.content.decode()

    # El JavaScript manda las mismas cabeceras.
    assert '"X-Ariasmos-Fragmento"' in leer("sistema/estaticos/js/mensajes.js")
    assert '"X-Ariasmos-Vivo": "1"' in leer("sistema/estaticos/js/rica.js")

    # X-Ariasmos-Licencia: marca la respuesta bloqueada por licencia vencida.
    vencer_licencia(central, monkeypatch)
    bloqueada = direccion.post(reverse("usuario_nuevo"), {})
    assert bloqueada.status_code == 403 and bloqueada["X-Ariasmos-Licencia"] == "solo-consulta"
    assert not [n for n in bloqueada.headers if n.lower().startswith("x-aries")]


# ---------------------------------------------------------------- 6


def test_6_aviso_de_actualizacion_con_producto_ariasmos_sigue_valido_y_el_instalador_se_llama_igual():
    from actualizaciones import aviso, servicios

    from pruebas.actualizaciones_ayudas import cambio, firmado, objeto_version, par

    privada, publica = par()
    datos, firma = firmado(privada, objeto_version())
    assert aviso.leer_version(datos, firma, publica)["producto"] == "ariasmos"
    for producto in ("aries", "Aries", "ARIASMOS"):
        otro, firma_otro = firmado(privada, dict(objeto_version(), producto=producto))
        with pytest.raises(aviso.AvisoInvalido) as error:
            aviso.leer_version(otro, firma_otro, publica)
        assert error.value.motivo == "producto", producto

    recuperacion, recuperacion_publica = par()
    _, nueva = par()
    datos, firma = cambio(recuperacion, nueva)
    assert aviso.leer_cambio_de_llave(datos, firma, recuperacion_publica)["llave_uso"] == nueva
    otro = aviso.serializar({"producto": "aries", "contador": 1, "llave_uso": nueva})
    with pytest.raises(aviso.AvisoInvalido):
        aviso.leer_cambio_de_llave(otro, recuperacion.sign(otro), recuperacion_publica)

    assert servicios.nombre_instalador("1.2.0") == "Ariasmos-1.2.0-instalador.exe"
    assert servicios.nombre_parcial("1.2.0") == "Ariasmos-1.2.0.parcial"


# ---------------------------------------------------------------- 7

# Valores copiados de origin/main (c1b823e) el 17 dic 2026.
SETUP = {
    "AppId": "{{0741FDFF-56E6-44BA-9BDF-2EC687A4381E}",
    "AppName": "Ariasmos",
    "DefaultDirName": "{commonpf}\\Ariasmos",
    "OutputBaseFilename": "Ariasmos-{#VersionApp}-instalador",
    "CloseApplicationsFilter": "Ariasmos.exe",
}
SERVICIOS = {
    "AriasmosWeb": {
        "executable": "%BASE%\\..\\python\\python.exe",
        "workingdirectory": "%BASE%\\..\\app\\sistema",
        "logpath": "%ProgramData%\\Ariasmos\\registros",
        "env": {"COBRO_INSTANCIA": "%ProgramData%\\Ariasmos\\instancia", "PYTHONUTF8": "1"},
    },
    "AriasmosTrabajador": {
        "executable": "%BASE%\\..\\python\\python.exe",
        "workingdirectory": "%BASE%\\..\\app\\sistema",
        "logpath": "%ProgramData%\\Ariasmos\\registros",
        "env": {"COBRO_INSTANCIA": "%ProgramData%\\Ariasmos\\instancia", "PYTHONUTF8": "1"},
    },
    "AriasmosTLS": {
        "executable": "%BASE%\\..\\caddy\\caddy.exe",
        "workingdirectory": "%ProgramData%\\Ariasmos\\caddy",
        "logpath": "%ProgramData%\\Ariasmos\\registros",
        "env": {"XDG_DATA_HOME": "%ProgramData%\\Ariasmos\\caddy\\datos", "XDG_CONFIG_HOME": "%ProgramData%\\Ariasmos\\caddy\\config"},
    },
}
LINEAS_PS1 = {
    "instalacion/herramientas/comun.ps1": ["$script:Servicios = @('AriasmosWeb', 'AriasmosTrabajador', 'AriasmosTLS')"],
    "instalacion/herramientas/instalar.ps1": ["Get-Service -Name 'AriasmosTLS'"],
    "instalacion/herramientas/conexion.ps1": ["[string]$Datos = (Join-Path $env:ProgramData 'Ariasmos'),"],
    "instalacion/herramientas/instalar-actualizacion.ps1": ["[string]$Datos = (Join-Path $env:ProgramData 'Ariasmos')"],
    "instalacion/herramientas/permiso-carpeta.ps1": ["[string]$Datos = (Join-Path $env:ProgramData 'Ariasmos'),"],
    "instalacion/herramientas/token-nuevo.ps1": ["[string]$Datos = (Join-Path $env:ProgramData 'Ariasmos')"],
    "instalacion/construir.ps1": [
        "foreach ($nombre in @('AriasmosWeb', 'AriasmosTrabajador', 'AriasmosTLS')) {",
        "$exe = Join-Path $escritorio 'Ariasmos.exe'",
    ],
    "instalacion/prueba-humo.ps1": [
        "$Programa = Join-Path ${env:ProgramFiles} 'Ariasmos'",
        "$Datos = Join-Path $env:ProgramData 'Ariasmos'",
        "$Exe = Join-Path $Programa 'Ariasmos.exe'",
        "$Servicios = @('AriasmosWeb', 'AriasmosTrabajador', 'AriasmosTLS')",
        "$RegistroVentana = Join-Path $env:LOCALAPPDATA 'Ariasmos\\registro.log'",
        "Get-ItemProperty -Path 'HKLM:\\SOFTWARE\\Ariasmos'",
    ],
}


def seccion(texto, nombre):
    encontrado = re.search(rf"^\[{nombre}\]\s*$(.*?)(?=^\[[A-Za-z]+\]\s*$|\Z)", texto, re.M | re.S)
    assert encontrado, f"Falta la sección [{nombre}]"
    return encontrado.group(1)


def test_7_identificadores_del_instalador_servicios_y_herramientas_identicos_a_main():
    iss = leer("instalacion/ariasmos.iss")
    setup = dict(re.findall(r"^([A-Za-z]+)=(.*?)\s*$", seccion(iss, "Setup"), re.M))
    assert {clave: setup.get(clave) for clave in SETUP} == SETUP

    subclaves = re.findall(r'Subkey:\s*"([^"]*)"', seccion(iss, "Registry"))
    assert subclaves and set(subclaves) == {"SOFTWARE\\Ariasmos"}
    codigo = seccion(iss, "Code")
    assert "RegQueryDWordValue(HKLM, 'SOFTWARE\\Ariasmos', 'Puerto', ValorPuerto)" in codigo
    assert "RegQueryStringValue(HKLM, 'SOFTWARE\\Ariasmos', 'Modo', Anterior)" in codigo
    assert "ExpandConstant('{commonappdata}\\Ariasmos')" in codigo
    ejecutables = re.findall(r'Filename:\s*"\{app\}\\([^"\\]+\.exe)"', seccion(iss, "Icons") + seccion(iss, "Run"))
    assert ejecutables and set(ejecutables) == {"Ariasmos.exe"}
    assert "<AssemblyName>Ariasmos</AssemblyName>" in leer("escritorio/Ariasmos/Ariasmos.csproj")

    for ident, esperado in SERVICIOS.items():
        raiz = ET.fromstring(leer(f"instalacion/servicios/{ident}.xml"))
        assert raiz.findtext("id") == ident
        actual = {
            "executable": raiz.findtext("executable"),
            "workingdirectory": raiz.findtext("workingdirectory"),
            "logpath": raiz.findtext("logpath"),
            "env": {e.get("name"): e.get("value") for e in raiz.findall("env")},
        }
        assert actual == esperado, ident
    assert sorted(p.stem for p in (INSTALACION / "servicios").glob("*.xml")) == sorted(SERVICIOS)

    faltan = [(ruta, linea) for ruta, lineas in LINEAS_PS1.items() for linea in lineas if linea not in leer(ruta)]
    assert not faltan, faltan
