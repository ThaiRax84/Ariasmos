"""Ataques 5 y 10 (parte del lanzador) del contrato 1.2.0 Mac, contra el protocolo de la sección 5.3."""
import os
import secrets
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from .ayudas import (
    CODIGO_SECRETO_INVALIDO,
    COOKIE,
    ESPERA_FIN,
    LISTO,
    acepta_conexiones,
    archivos_que_contienen,
    es_prohibido,
    ips_de_dispositivos,
    orden,
    pedir,
    procesos_de,
    vivo,
)

IP_FALSA = "203.0.113.77"  # TEST-NET-3: nunca es una computadora real


def otro_secreto(secreto):
    while True:
        nuevo = secrets.token_hex(32)
        if nuevo != secreto:
            return nuevo


# 5. Otro programa o una página habla con 127.0.0.1:<puerto> ------------------------------------


def test_5_sin_cookie_o_con_cookie_equivocada_responde_403(mac):
    _, puerto, secreto = mac.servidor()
    casos = {
        "sin cookie": {},
        "sin cookie, a estáticos": {"ruta": "/static/css/sistema.css"},
        "sin cookie, POST": {"metodo": "POST", "cuerpo": "a=1"},
        "otro secreto": {"cookie": f"{COOKIE}={otro_secreto(secreto)}"},
        "secreto en mayúsculas": {"cookie": f"{COOKIE}={secreto.upper()}"},
        "secreto recortado": {"cookie": f"{COOKIE}={secreto[:-1]}"},
        "secreto con un carácter de más": {"cookie": f"{COOKIE}={secreto}0"},
        "cookie vacía": {"cookie": f"{COOKIE}="},
        "el secreto en otra cookie": {"cookie": f"otra={secreto}"},
        "nombre de cookie en mayúsculas": {"cookie": f"{COOKIE.upper()}={secreto}"},
        "el secreto en la dirección": {"ruta": f"/?{COOKIE}={secreto}"},
        "el secreto en otra cabecera": {"cabeceras": {"Authorization": f"Bearer {secreto}", "X-Aries-Arranque": secreto}},
    }
    fallas = [nombre for nombre, caso in casos.items() if not es_prohibido(pedir(puerto, **caso))]
    assert not fallas, f"Sin la cookie exacta del arranque no respondió 403 «Acceso no permitido.» (text/plain, no-store): {fallas}"
    for cookie in (f"{COOKIE}={secreto}", f"dispositivo=abc; {COOKIE}={secreto}; sessionid=xyz"):
        estado, _, _ = pedir(puerto, cookie=cookie)
        assert estado != 403, f"Control: con la cookie correcta ({cookie!r}) también respondió 403"


def test_5_otro_host_responde_403_aunque_la_cookie_sea_correcta(mac):
    _, puerto, secreto = mac.servidor()
    cookie = f"{COOKIE}={secreto}"
    hosts = [
        f"localhost:{puerto}",
        "127.0.0.1",
        f"127.0.0.1:{puerto + 1 if puerto < 65535 else puerto - 1}",
        f"atacante.example:{puerto}",
        "atacante.example",
        f"127.0.0.1.atacante.example:{puerto}",
        f"127.0.0.1:{puerto}.atacante.example",
        f"[::1]:{puerto}",
        f"127.000.000.001:{puerto}",
        f"2130706433:{puerto}",
        False,
    ]
    fallas = [h for h in hosts if not es_prohibido(pedir(puerto, host=h, cookie=cookie))]
    assert not fallas, f"Con un Host distinto de 127.0.0.1:{puerto} (rebote de DNS) no respondió 403: {fallas}"
    estado, _, _ = pedir(puerto, host=f"127.0.0.1:{puerto}", cookie=cookie)
    assert estado != 403, "Control: con Host y cookie correctos respondió 403"


def test_5_las_cabeceras_de_proxy_no_llegan_al_programa(mac):
    """Con la cookie correcta, X-Forwarded-*/Forwarded no cambian la IP que el programa registra (prueba de humo 7.5).

    `/asistente/` es libre en una instalación sin configurar, así que la petición registra una computadora nueva con su IP.
    """
    servidor, puerto, secreto = mac.servidor()
    falsas = {
        "X-Forwarded-For": IP_FALSA,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "atacante.example",
        "X-Forwarded-Port": "443",
        "Forwarded": f"for={IP_FALSA};proto=https;host=atacante.example",
    }
    assert es_prohibido(pedir(puerto, cabeceras=falsas)), "Sin cookie pero con cabeceras de proxy no respondió 403"
    estado, cabeceras, cuerpo = pedir(puerto, ruta="/asistente/", cookie=f"{COOKIE}={secreto}", cabeceras=falsas)
    assert estado != 403, "Control: con la cookie correcta respondió 403"
    assert "atacante.example" not in cabeceras.get("location", "") and not cabeceras.get("location", "").startswith("https:"), cabeceras
    assert b"atacante.example" not in cuerpo
    servidor.cerrar_entrada()
    assert servidor.termina_en() is not None
    ips = ips_de_dispositivos(mac.instancia)
    assert ips, "Control: la petición con cookie no registró ninguna computadora nueva (no llegó al programa)"
    assert IP_FALSA not in ips, f"El programa registró la IP de X-Forwarded-For/Forwarded: {ips}"
    assert set(ips) == {"127.0.0.1"}, ips


def test_5_el_secreto_no_aparece_en_argumentos_entorno_disco_ni_registros(mac):
    servidor, puerto, secreto = mac.servidor()
    respuestas = [
        pedir(puerto),
        pedir(puerto, cookie=f"{COOKIE}={otro_secreto(secreto)}"),
        pedir(puerto, cookie=f"{COOKIE}={secreto}"),
        pedir(puerto, ruta="/asistente/", cookie=f"{COOKIE}={secreto}"),
    ]
    for estado, cabeceras, cuerpo in respuestas:
        assert secreto not in str(cabeceras) and secreto.encode() not in cuerpo, "El secreto salió en una respuesta"
    for pid in procesos_de(servidor.proceso.pid):
        for parte in ("cmdline", "environ"):
            try:
                contenido = Path(f"/proc/{pid}/{parte}").read_bytes()
            except OSError:
                continue
            assert secreto.encode() not in contenido, f"El secreto está en {parte} del proceso {pid}"
    servidor.cerrar_entrada()
    assert servidor.termina_en() is not None, "El servidor no terminó al cerrar su entrada"
    assert secreto not in "\n".join(servidor.salida), "El secreto salió en la salida del servidor (servidor.log)"
    en_disco = archivos_que_contienen(mac.raiz, secreto)
    assert not en_disco, f"El secreto quedó escrito en disco: {en_disco}"


@pytest.mark.parametrize(
    "entrada",
    [
        "",
        "\n",
        "A" * 64 + "\n",
        "a" * 63 + "\n",
        "a" * 65 + "\n",
        "g" * 64 + "\n",
        " " + "a" * 64 + "\n",
        "a" * 64 + " \n",
        "a" * 32 + "\n" + "a" * 32 + "\n",
    ],
    ids=["sin_renglon", "vacio", "mayusculas", "63", "65", "no_hex", "espacio_antes", "espacio_despues", "partido"],
)
def test_5_un_secreto_invalido_no_arranca_el_servidor(mac, entrada):
    hijo = mac.hijo("servidor", entrada=entrada)
    hijo.cerrar_entrada()
    codigo = hijo.termina_en(60)
    assert codigo == CODIGO_SECRETO_INVALIDO, f"Con el secreto {entrada!r} el servidor no salió con 2 (salió con {codigo}):\n{hijo.texto()}"
    assert not any(LISTO.match(r) for r in hijo.salida), "Con un secreto inválido llegó a imprimir LISTO"


# 10. Dos copias o procesos huérfanos ----------------------------------------------------------


def test_10_dos_lanzadores_sobre_los_mismos_datos_no_cruzan_su_secreto(mac):
    uno, puerto_uno, secreto_uno = mac.servidor()
    dos, puerto_dos, secreto_dos = mac.servidor()
    assert secreto_uno != secreto_dos and puerto_uno != puerto_dos
    assert es_prohibido(pedir(puerto_uno, cookie=f"{COOKIE}={secreto_dos}")), "El secreto del segundo arranque abrió el primer servidor"
    assert es_prohibido(pedir(puerto_dos, cookie=f"{COOKIE}={secreto_uno}")), "El secreto del primer arranque abrió el segundo servidor"
    assert pedir(puerto_uno, cookie=f"{COOKIE}={secreto_uno}")[0] != 403
    assert pedir(puerto_dos, cookie=f"{COOKIE}={secreto_dos}")[0] != 403
    uno.cerrar_entrada()
    dos.cerrar_entrada()
    assert uno.termina_en() is not None and dos.termina_en() is not None, "Algún servidor siguió vivo al cerrar su entrada"


PADRE = textwrap.dedent(
    """
    import subprocess, sys, time
    hijo = subprocess.Popen(sys.argv[2:], stdin=subprocess.PIPE, env=__ENV__, cwd=__ENV__["HOME"])
    hijo.stdin.write((sys.argv[1] + "\\n").encode()); hijo.stdin.flush()
    print("HIJO", hijo.pid, flush=True)
    time.sleep(3600)
    """
)


def configurar_negocio(mac):
    mac.manage(
        "shell",
        "-c",
        "from configuracion.models import Negocio; Negocio.objects.update_or_create(pk=1, defaults={'nombre': 'Negocio de prueba', 'configurado': True})",
    )


@pytest.mark.parametrize("caso", ["servidor", "trabajador", "la_app_se_cae"])
def test_10_los_hijos_mueren_al_cerrarse_su_entrada(mac, caso):
    if caso == "servidor":
        hijo, puerto, _ = mac.servidor()
        pid = hijo.proceso.pid
        hijo.cerrar_entrada()
        codigo = hijo.termina_en()
        assert codigo == 0, f"Al cerrar su entrada el servidor no terminó con 0 en {ESPERA_FIN} s (código {codigo})"
        assert not acepta_conexiones(puerto), "El puerto sigue atendiendo tras cerrar la entrada"
    elif caso == "trabajador":
        configurar_negocio(mac)
        hijo = mac.hijo("trabajador")
        time.sleep(3)
        assert hijo.proceso.poll() is None, f"El trabajador de una instalación configurada terminó antes de cerrar su entrada:\n{hijo.texto()}"
        hijo.cerrar_entrada()
        codigo = hijo.termina_en()
        assert codigo == 0, f"Al cerrar su entrada el trabajador no terminó con 0 en {ESPERA_FIN} s (código {codigo})"
        pid = hijo.proceso.pid
    else:
        secreto = secrets.token_hex(32)
        guion = PADRE.replace("__ENV__", repr(mac.env))
        padre = subprocess.Popen(
            [sys.executable, "-c", guion, secreto, *orden(mac.recursos, "servidor")],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            pid, puerto = None, None
            limite = time.monotonic() + 90
            while (pid is None or puerto is None) and time.monotonic() < limite:
                renglon = padre.stdout.readline().decode("utf-8", "replace").strip()
                if not renglon and padre.poll() is not None:
                    break
                if renglon.startswith("HIJO "):
                    pid = int(renglon.split()[1])
                elif LISTO.match(renglon):
                    puerto = int(renglon.split()[1])
            assert pid and puerto, "El servidor no llegó a LISTO bajo la app simulada"
            os.kill(padre.pid, signal.SIGKILL)
            padre.wait(timeout=10)
            limite = time.monotonic() + ESPERA_FIN
            while vivo(pid) and time.monotonic() < limite:
                time.sleep(0.1)
            assert not vivo(pid), f"La app murió y el servidor siguió vivo {ESPERA_FIN} s después (huérfano)"
            assert not acepta_conexiones(puerto), "El puerto del huérfano sigue atendiendo"
        finally:
            for resto in (padre.pid, pid):
                try:
                    if resto:
                        os.kill(resto, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    assert not vivo(pid)


def test_10_carpetas_0700_y_archivos_0600_aunque_el_padre_sea_permisivo(mac):
    """La instancia la crean `manage inicializar`/`migrate` y la usa `servidor` con umask 022 en el padre: el lanzador pone 077."""
    servidor, puerto, secreto = mac.servidor()
    assert pedir(puerto, cookie=f"{COOKIE}={secreto}")[0] != 403
    mac.manage("inicializar", "--nuevo-token")
    servidor.cerrar_entrada()
    assert servidor.termina_en() is not None
    malos = []
    for carpeta, subcarpetas, archivos in os.walk(mac.instancia):
        modo = os.stat(carpeta).st_mode & 0o777
        if modo != 0o700:
            malos.append(f"{carpeta} {oct(modo)}")
        for nombre in archivos:
            ruta = Path(carpeta) / nombre
            modo = os.lstat(ruta).st_mode & 0o777
            if modo != 0o600:
                malos.append(f"{ruta} {oct(modo)}")
    assert not malos, "Otra cuenta de la Mac podría leer o entrar: " + "; ".join(malos)
