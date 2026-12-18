import contextlib
import http.client
import importlib.util
import select
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

RAIZ_REPO = Path(__file__).resolve().parents[3]
ORIGEN = RAIZ_REPO / "mac" / "Recursos" / "lanzador_mac.py"
SECRETO = "ab" * 32
OTRO_SECRETO = "cd" * 32
solo_linux = pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="Necesita /proc de Linux")


@pytest.fixture(scope="module")
def paquete(tmp_path_factory):
    base = tmp_path_factory.mktemp("paquete")
    (base / "lanzador").mkdir()
    shutil.copy(ORIGEN, base / "lanzador" / "lanzador_mac.py")
    (base / "app").symlink_to(RAIZ_REPO)
    datos = base / "datos"
    datos.mkdir(mode=0o700)
    (base / "home").mkdir()
    return base


def entorno_de(paquete):
    return {
        "HOME": str(paquete / "home"),
        "PATH": "/usr/bin:/bin",
        "LANG": "es_MX.UTF-8",
        "COBRO_INSTANCIA": str(paquete / "datos" / "instancia"),
    }


def lanzar(paquete, *orden):
    orden_completa = [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(paquete / "lanzador" / "lanzador_mac.py"), *orden]
    return subprocess.Popen(orden_completa, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=entorno_de(paquete))


def leer_renglon(proceso, limite=60):
    listo, _, _ = select.select([proceso.stdout], [], [], limite)
    assert listo, "El proceso no escribió nada a tiempo"
    return proceso.stdout.readline().decode("utf-8").rstrip("\n")


def correr(paquete, *orden):
    proceso = lanzar(paquete, *orden)
    salida, _ = proceso.communicate(timeout=300)
    return proceso.returncode, salida.decode("utf-8")


@pytest.fixture(scope="module")
def instancia(paquete):
    codigo, salida = correr(paquete, "manage", "inicializar", "--sin-https")
    assert codigo == 0, salida
    codigo, salida = correr(paquete, "manage", "migrate", "--noinput")
    assert codigo == 0, salida
    return paquete / "datos" / "instancia"


@contextlib.contextmanager
def con_servidor(paquete, secreto=SECRETO):
    with lanzar(paquete, "servidor") as proceso:
        proceso.stdin.write(f"{secreto}\n".encode("ascii"))
        proceso.stdin.flush()
        aviso = leer_renglon(proceso)
        assert aviso.startswith("LISTO "), aviso
        try:
            yield proceso, int(aviso.split()[1])
        finally:
            proceso.kill()


def pedir(puerto, host=None, cookie=None, cabeceras=None):
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=30)
    conexion.putrequest("GET", "/", skip_host=True)
    conexion.putheader("Host", host or f"127.0.0.1:{puerto}")
    if cookie is not None:
        conexion.putheader("Cookie", cookie)
    for nombre, valor in (cabeceras or {}).items():
        conexion.putheader(nombre, valor)
    conexion.endheaders()
    respuesta = conexion.getresponse()
    cuerpo = respuesta.read()
    conexion.close()
    return respuesta.status, respuesta, cuerpo


def modo(ruta):
    return stat.S_IMODE(ruta.stat().st_mode)


def esperar_fin(proceso, limite=5):
    inicio = time.monotonic()
    codigo = proceso.wait(timeout=limite)
    return codigo, time.monotonic() - inicio


def test_manage_version_usa_el_programa_real(paquete):
    codigo, salida = correr(paquete, "manage", "version")
    assert codigo == 0, salida
    assert salida.strip().split()[-1] == (RAIZ_REPO / "VERSION").read_text(encoding="utf-8").strip()


def test_los_datos_quedan_privados(instancia):
    assert modo(instancia.parent) == 0o700
    assert modo(instancia) == 0o700
    assert modo(instancia / "configuracion.json") == 0o600
    assert modo(instancia / "cobro.sqlite3") == 0o600


@solo_linux
def test_arranca_en_loopback_con_puerto_del_sistema(paquete, instancia):
    with con_servidor(paquete) as (_, puerto):
        assert 1024 <= puerto <= 65535
        escuchando = [renglon.split() for renglon in Path("/proc/net/tcp").read_text().splitlines()[1:]]
        direcciones = [campos[1] for campos in escuchando if campos[3] == "0A"]
        assert [d for d in direcciones if d.endswith(f":{puerto:04X}")] == [f"0100007F:{puerto:04X}"]


def test_rechaza_sin_cookie_con_cookie_equivocada_y_otro_host(paquete, instancia):
    with con_servidor(paquete) as (_, puerto):
        estado, respuesta, cuerpo = pedir(puerto)
        assert estado == 403
        assert cuerpo == b"Acceso no permitido."
        assert respuesta.getheader("Cache-Control") == "no-store"
        assert respuesta.getheader("Content-Type").startswith("text/plain")
        assert pedir(puerto, cookie=f"aries_arranque={OTRO_SECRETO}")[0] == 403
        assert pedir(puerto, cookie="aries_arranque=")[0] == 403
        assert pedir(puerto, cookie=f"otra={SECRETO}")[0] == 403
        assert pedir(puerto, cookie=f"aries_arranque={SECRETO}", host=f"otro.example:{puerto}")[0] == 403
        assert pedir(puerto, cookie=f"aries_arranque={SECRETO}", host="127.0.0.1")[0] == 403
        assert pedir(puerto, cookie=f"aries_arranque={SECRETO}", host=f"localhost:{puerto}")[0] == 403
        assert pedir(puerto, cookie=f"aries_arranque={SECRETO}", host=f"127.0.0.1:{puerto + 1}")[0] == 403
        assert pedir(puerto, cookie=f"aries_arranque={SECRETO}; aries_arranque={OTRO_SECRETO}")[0] == 403


def test_acepta_la_cookie_correcta_y_no_la_pasa_a_django(paquete, instancia):
    with con_servidor(paquete) as (_, puerto):
        estado, respuesta, _ = pedir(puerto, cookie=f"dispositivo=x; aries_arranque={SECRETO}")
        assert estado != 403
        assert SECRETO not in "".join(valor for _, valor in respuesta.getheaders())


@solo_linux
def test_el_secreto_no_queda_en_argumentos_entorno_disco_ni_registros(paquete, instancia):
    with con_servidor(paquete) as (proceso, puerto):
        pedir(puerto, cookie=f"aries_arranque={SECRETO}")
        pedir(puerto)
        raiz = Path(f"/proc/{proceso.pid}")
        assert SECRETO.encode() not in (raiz / "cmdline").read_bytes()
        assert SECRETO.encode() not in (raiz / "environ").read_bytes()
        proceso.stdin.close()
        esperar_fin(proceso)
        registro = proceso.stdout.read()
    assert SECRETO.encode() not in registro
    for carpeta in (paquete / "datos", paquete / "home"):
        for ruta in carpeta.rglob("*"):
            if ruta.is_file():
                assert SECRETO.encode() not in ruta.read_bytes(), ruta


def test_los_archivos_que_crea_el_servidor_son_privados(paquete, instancia):
    with con_servidor(paquete) as (_, puerto):
        pedir(puerto, cookie=f"aries_arranque={SECRETO}")
        for ruta in (paquete / "datos").rglob("*"):
            permitido = 0o700 if ruta.is_dir() else 0o600
            assert modo(ruta) == permitido, ruta


def test_el_servidor_muere_al_cerrarse_la_entrada(paquete, instancia):
    with con_servidor(paquete) as (proceso, puerto):
        proceso.stdin.close()
        codigo, tardo = esperar_fin(proceso)
    assert codigo == 0
    assert tardo < 5
    with pytest.raises(OSError):
        http.client.HTTPConnection("127.0.0.1", puerto, timeout=2).request("GET", "/")


@pytest.mark.parametrize("renglon", [b"", b"\n", b"AB" * 32 + b"\n", b"ab" * 31 + b"\n", b"ab" * 33 + b"\n", b"ab" * 32 + b"\r\n", b"zz" * 32 + b"\n", b" " + b"ab" * 32 + b"\n"])
def test_un_secreto_invalido_sale_con_2(paquete, instancia, renglon):
    with lanzar(paquete, "servidor") as proceso:
        proceso.stdin.write(renglon)
        proceso.stdin.close()
        salida = proceso.stdout.read().decode("utf-8")
        assert proceso.wait(timeout=10) == 2
    assert "LISTO" not in salida


def test_el_trabajador_sin_configurar_sale_con_1(paquete, instancia):
    with lanzar(paquete, "trabajador") as proceso:
        salida = proceso.stdout.read().decode("utf-8")
        assert proceso.wait(timeout=60) == 1
    assert "La instalación todavía no está configurada" in salida


def test_el_trabajador_muere_al_cerrarse_la_entrada(paquete, instancia):
    codigo, salida = correr(
        paquete, "manage", "shell", "-c",
        "from configuracion.models import Negocio; Negocio.objects.create(pk=1, nombre='Prueba', configurado=True)",
    )
    assert codigo == 0, salida
    with lanzar(paquete, "trabajador") as primero:
        try:
            assert leer_renglon(primero, 180).split()[0] in {"ok", "FALLA"}
            primero.stdin.close()
            codigo, tardo = esperar_fin(primero)
            assert codigo == 0
            assert tardo < 5
        finally:
            primero.kill()


def test_una_orden_desconocida_sale_con_64(paquete):
    for orden in ([], ["otra"], ["servidor", "extra"], ["trabajador", "extra"]):
        codigo, salida = correr(paquete, *orden)
        assert codigo == 64, salida


def cargar_lanzador():
    especificacion = importlib.util.spec_from_file_location("lanzador_mac_prueba", ORIGEN)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def guardia_con_waitress():
    from waitress import create_server

    lanzador = cargar_lanzador()
    vistos = {}

    def eco(entorno, responder):
        vistos.clear()
        vistos.update({k: v for k, v in entorno.items() if k.startswith("HTTP_") or k == "REMOTE_ADDR"})
        responder("200 OK", [("Content-Type", "text/plain"), ("Content-Length", "2")])
        return [b"ok"]

    servidor = create_server(lanzador.Guardia(eco, SECRETO), host="127.0.0.1", port=0, threads=2, clear_untrusted_proxy_headers=True)
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    yield servidor.effective_port, vistos
    servidor._map.clear()
    hilo.join(timeout=10)
    servidor.socket.close()


def test_las_cabeceras_de_proxy_no_llegan_al_programa(guardia_con_waitress):
    puerto, vistos = guardia_con_waitress
    estado, _, _ = pedir(
        puerto,
        cookie=f"dispositivo=abc; aries_arranque={SECRETO}; sesion=xyz",
        cabeceras={
            "X-Forwarded-For": "9.9.9.9",
            "X-Forwarded-Host": "otro.example",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Port": "443",
            "Forwarded": "for=9.9.9.9",
        },
    )
    assert estado == 200
    assert not [clave for clave in vistos if "FORWARDED" in clave]
    assert vistos["HTTP_COOKIE"] == "dispositivo=abc; sesion=xyz"
    assert vistos["REMOTE_ADDR"] == "127.0.0.1"


def test_sin_otras_cookies_no_queda_cabecera_de_cookie(guardia_con_waitress):
    puerto, vistos = guardia_con_waitress
    assert pedir(puerto, cookie=f"aries_arranque={SECRETO}")[0] == 200
    assert "HTTP_COOKIE" not in vistos


def test_las_cabeceras_de_proxy_no_abren_la_puerta(guardia_con_waitress):
    puerto, vistos = guardia_con_waitress
    estado, _, _ = pedir(puerto, cabeceras={"X-Forwarded-For": "127.0.0.1", "X-Forwarded-Host": f"127.0.0.1:{puerto}"})
    assert estado == 403
    assert not vistos


def test_el_texto_de_la_cookie_no_latin1_se_rechaza_sin_error(guardia_con_waitress):
    puerto, _ = guardia_con_waitress
    conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=10)
    conexion.putrequest("GET", "/", skip_host=True)
    conexion.putheader("Host", f"127.0.0.1:{puerto}")
    conexion.putheader("Cookie", "aries_arranque=" + "é".encode("latin-1").decode("latin-1"))
    conexion.endheaders()
    assert conexion.getresponse().status == 403
    conexion.close()
