"""P9 y P10 del contrato 22: un solo ayudante de envío en el JS y el bloqueo cargado en las pantallas sin sesión y del asistente."""
import json
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from pruebas.conftest import CONTRASENA, nuevo_usuario
from pruebas.test_asistente import paso_inicio
from pruebas.test_formularios_adaptables import rutas_sin_argumentos

from .ayudas import carga_script_del_bloqueo, leer_pagina, recorrer_asistente

# ---------------------------------------------------------------- P9

# `algo.submit(`, `algo.submit.call(`, `algo.submit.apply(` y `algo["submit"](`; `requestSubmit` no cuenta (dispara el evento submit).
ENVIO_DIRECTO = re.compile(r"""(?:\.\s*submit\s*(?:\(|\.\s*(?:call|apply)\s*\()|\[\s*["']submit["']\s*\]\s*(?:\(|\.\s*(?:call|apply)\s*\())""")
DESHABILITAR = re.compile(r"\.disabled\s*=\s*true\b")


def _carpeta_js():
    import proyecto

    return Path(proyecto.__file__).resolve().parent.parent / "estaticos" / "js"


def _sin_comentarios(texto):
    texto = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), texto, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", texto)


def test_p9_ningun_js_envia_un_formulario_fuera_del_ayudante_unico():
    carpeta = _carpeta_js()
    archivos = sorted(carpeta.rglob("*.js"))
    assert archivos and (carpeta / "sistema.js").exists()
    sitios = []
    for archivo in archivos:
        texto = _sin_comentarios(archivo.read_text(encoding="utf-8"))
        for encontrado in ENVIO_DIRECTO.finditer(texto):
            linea = texto.count("\n", 0, encontrado.start()) + 1
            sitios.append((archivo.name, linea, texto.splitlines()[linea - 1].strip()[:140]))
    # El ayudante único (en sistema.js, junto al bloqueo) puede tener una sola llamada directa; nadie más.
    fuera = [s for s in sitios if s[0] != "sistema.js"]
    assert not fuera, f"Envíos directos fuera del ayudante único: {fuera}"
    assert len(sitios) <= 1, f"sistema.js tiene más de una llamada directa a submit: {sitios}"


def test_p9_sistema_js_sigue_sin_deshabilitar_botones():
    texto = _sin_comentarios((_carpeta_js() / "sistema.js").read_text(encoding="utf-8"))
    assert not DESHABILITAR.search(texto), "sistema.js usa .disabled = true"


# ---------------------------------------------------------------- P10


def _problemas_de_bloqueo(nombre, html):
    lector = leer_pagina(html)
    problemas = []
    posts = [f for f in lector.formularios if f["metodo"] == "post"]
    if posts and not carga_script_del_bloqueo(lector):
        problemas.append(f"{nombre}: tiene formulario POST y no carga el script del bloqueo")
    for numero, formulario in enumerate(posts):
        if not formulario["botones"]:
            problemas.append(f"{nombre}: el formulario POST {numero} no tiene botón de envío para bloquear")
    return problemas


def _revisar(problemas, vistas, nombre, respuesta):
    if respuesta.status_code == 200 and "text/html" in respuesta.get("Content-Type", ""):
        vistas.append(nombre)
        problemas.extend(_problemas_de_bloqueo(nombre, respuesta.content.decode()))


@pytest.mark.django_db
def test_p10_el_asistente_carga_el_bloqueo_en_cada_paso():
    problemas, vistas = [], []
    recorrer_asistente("escuela", al_ver=lambda paso, r: _revisar(problemas, vistas, f"asistente:{paso}", r))
    # «Revisar» solo aparece al importar un archivo de plantilla.
    with open(settings.PLANTILLAS_NEGOCIO / "generico.json", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    datos["nombre"] = "Negocio importado ficticio"
    subida = SimpleUploadedFile("ficticia.json", json.dumps(datos).encode("utf-8"), content_type="application/json")
    from configuracion.models import AvanceAsistente, Negocio

    Negocio.objects.all().delete()
    AvanceAsistente.objects.all().delete()
    otro = Client()
    respuesta = otro.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "importar", subida))
    assert respuesta.status_code == 302 and respuesta.url == reverse("asistente:revisar"), respuesta.status_code
    _revisar(problemas, vistas, "asistente:revisar", otro.get(reverse("asistente:revisar")))
    assert {f"asistente:{p}" for p in ("inicio", "marca", "personalizar", "grupos", "conceptos", "credito", "pago", "caja", "reglas", "cortes", "usuario", "codigo", "revisar")} <= set(vistas), vistas
    assert not problemas, problemas


@pytest.mark.django_db
def test_p10_el_paso_licencia_carga_el_bloqueo(tmp_path, monkeypatch):
    import base64
    import json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from licencias import llaves

    from selladas.licencia_autenticador.ayudas import crudos

    ruta = tmp_path / "llaves.json"
    ruta.write_text(json.dumps({"licencias": [base64.b64encode(crudos(Ed25519PrivateKey.generate())).decode()]}), encoding="utf-8")
    monkeypatch.setattr(llaves, "RUTA", ruta)
    respuesta = Client().get(reverse("asistente:licencia"))
    assert respuesta.status_code == 200
    problemas, vistas = [], []
    _revisar(problemas, vistas, "asistente:licencia", respuesta)
    assert vistas and not problemas, problemas


@pytest.mark.django_db
def test_p10_las_pantallas_sin_sesion_cargan_el_bloqueo(personas, credencial):
    c = Client()
    c.cookies[settings.COOKIE_DISPOSITIVO] = credencial
    problemas, vistas = [], []
    for nombre in rutas_sin_argumentos():
        if nombre.startswith("asistente:") or nombre == "salir":
            continue
        respuesta = c.get(reverse(nombre))
        _revisar(problemas, vistas, nombre, respuesta)
    # El paso del código solo se ve con la contraseña ya puesta.
    usuario = nuevo_usuario("ventanilla", personas["op"].rol, con_totp=True)
    paso = c.post(reverse("entrar"), {"usuario": usuario.usuario, "contrasena": CONTRASENA})
    assert paso.status_code == 302 and paso.url == reverse("entrar_codigo")
    _revisar(problemas, vistas, "entrar_codigo", c.get(reverse("entrar_codigo")))
    for imprescindible in ("entrar", "activar", "entrar_codigo"):
        assert imprescindible in vistas, f"No se pudo ver la pantalla sin sesión «{imprescindible}» ({vistas})"
    assert not problemas, problemas
