"""Ataques 8 a 10 del contrato 1.2.0 (fase 1): lo que ve la persona dice «Aries», sale de nucleo.marca y no se altera desde fuera.

Hoy fallan: nucleo/marca.py no existe y las pantallas dicen «Ariasmos».
"""
import re
from pathlib import Path

import pytest
from django.urls import reverse
from proyecto.version import actual

from pruebas.conftest import cliente

from .ayudas import (
    ANTERIOR,
    NOMBRE,
    OTRO,
    SECUNDARIO,
    asistente,
    dice,
    dice_ariasmos,
    escenario,
    paginas,
    pdf_del_recibo,
    texto_pdf,
    texto_visible,
    visibles,
)

RAIZ = Path(__file__).resolve().parents[2]
HOSTIL = 'Zor<b id="inyectado">&baxe'
EXTERNOS = {
    "QUERY": {"nombre": OTRO, "programa": OTRO, "marca": OTRO, "producto": OTRO, "programa.nombre": OTRO},
    "HEADERS": {
        "HTTP_X_ARIASMOS_NOMBRE": OTRO,
        "HTTP_X_ARIES_NOMBRE": OTRO,
        "HTTP_X_PROGRAMA": OTRO,
        "HTTP_ACCEPT_LANGUAGE": OTRO,
        "HTTP_USER_AGENT": f"{OTRO}/9.9.9 principal",
        "HTTP_REFERER": f"https://caja-01/?nombre={OTRO}",
    },
}


@pytest.fixture
def datos(personas, central, monkeypatch, settings, tmp_path):
    return escenario(personas, central, monkeypatch, settings, tmp_path)


def cambiar_nombre(monkeypatch, nombre):
    from nucleo import marca

    monkeypatch.setattr(marca, "NOMBRE", nombre)


# ---------------------------------------------------------------- 8


def test_8_ninguna_pantalla_muestra_ariasmos_y_todas_dicen_aries(datos):
    from nucleo import marca  # noqa: F401  el nombre visible sale de aquí (contrato)

    textos = visibles(paginas(datos))
    con_ariasmos = [n for n, t in textos.items() if dice_ariasmos(t)]
    assert not con_ariasmos, {n: re.findall(r".{0,40}ariasmos.{0,40}", textos[n], re.I) for n in con_ariasmos}
    sin_aries = [n for n, t in textos.items() if not dice(t, NOMBRE)]
    assert not sin_aries, f"No dicen «{NOMBRE}»: {sin_aries}"
    version = actual()
    assert f"{NOMBRE} {version}".lower() in textos["inicio"].lower(), "El pie no dice «Aries {versión}»"
    assert "hecho con aries" in textos["recibo"].lower() and "hecho con aries" in textos["ficha de pago"].lower()
    assert dice(textos["entrada"], SECUNDARIO), "La pantalla de entrada no lleva «logariasmoús»"


@pytest.mark.django_db
def test_8_el_asistente_no_muestra_ariasmos_y_dice_aries_con_el_secundario():
    from nucleo import marca  # noqa: F401  el nombre visible sale de aquí (contrato)

    texto = texto_visible(asistente())
    assert not dice_ariasmos(texto), re.findall(r".{0,40}ariasmos.{0,40}", texto, re.I)
    assert dice(texto, NOMBRE) and dice(texto, SECUNDARIO)


# ---------------------------------------------------------------- 9


def test_9_al_cambiar_nucleo_marca_cambian_las_pantallas_y_el_pdf_del_recibo(datos, monkeypatch):
    cambiar_nombre(monkeypatch, OTRO)
    textos = visibles(paginas(datos))
    sin_otro = [n for n, t in textos.items() if not dice(t, OTRO)]
    con_aries = [n for n, t in textos.items() if dice(t, NOMBRE)]
    assert not sin_otro and not con_aries, f"No usan nucleo.marca.NOMBRE: {sin_otro}; dicen «{NOMBRE}» escrito a mano: {con_aries}"
    assert f"{OTRO} {actual()}".lower() in textos["inicio"].lower()
    pdf = texto_pdf(pdf_del_recibo(datos))
    assert OTRO.upper() in pdf and NOMBRE.upper() not in pdf and ANTERIOR.upper() not in pdf, pdf[-200:]


@pytest.mark.django_db
def test_9_y_10_el_asistente_sale_de_nucleo_marca_escapado_y_no_se_altera_desde_fuera(monkeypatch):
    externo = texto_visible(asistente(QUERY_STRING="nombre=" + OTRO + "&programa=" + OTRO, **EXTERNOS["HEADERS"]))
    assert dice(externo, NOMBRE) and not dice(externo, OTRO), "El nombre del asistente cambió con un parámetro o una cabecera"
    cambiar_nombre(monkeypatch, OTRO)
    texto = texto_visible(asistente())
    assert dice(texto, OTRO) and not dice(texto, NOMBRE), "El asistente no usa nucleo.marca.NOMBRE"
    cambiar_nombre(monkeypatch, HOSTIL)
    html = asistente()
    assert not re.search(r'<b id="inyectado">', html, re.I), "El nombre salió sin escapar en el asistente"
    assert 'zor<b id="inyectado">&baxe' in texto_visible(html).lower()


def test_9_un_solo_lugar_python_escritorio_instalador_y_ninguno_a_mano():
    from nucleo import marca

    assert (marca.NOMBRE, marca.NOMBRE_SECUNDARIO, marca.NOMBRE_ANTERIOR) == (NOMBRE, SECUNDARIO, ANTERIOR)

    cs = (RAIZ / "escritorio" / "Nucleo" / "Marca.cs").read_text(encoding="utf-8-sig")
    assert re.search(r"namespace\s+Ariasmos\.Nucleo\b", cs)
    assert re.search(r'public\s+const\s+string\s+Nombre\s*=\s*"([^"]*)"\s*;', cs).group(1) == marca.NOMBRE
    assert re.search(r'public\s+const\s+string\s+Secundario\s*=\s*"([^"]*)"\s*;', cs).group(1) == marca.NOMBRE_SECUNDARIO

    iss = (RAIZ / "instalacion" / "ariasmos.iss").read_text(encoding="utf-8-sig")
    assert re.search(r'^#define\s+NombreVisible\s+"([^"]*)"\s*$', iss, re.M).group(1) == marca.NOMBRE
    for clave in ("AppVerName", "UninstallDisplayName"):
        valor = re.search(rf"^{clave}=(.*)$", iss, re.M).group(1)
        assert "{#NombreVisible}" in valor and "Ariasmos" not in valor, (clave, valor)

    escrito = re.compile(r"(?<!\w)(Aries|ARIES|A R I E S|logariasmo)(?!\w)")
    a_mano = []
    for carpeta, patrones in (("sistema/plantillas_html", ("*.html", "*.txt")), ("sistema", ("*.py",)), ("sistema/estaticos/js", ("*.js",))):
        for patron in patrones:
            for archivo in (RAIZ / carpeta).rglob(patron):
                if "migrations" in archivo.parts:
                    continue
                if escrito.search(archivo.read_text(encoding="utf-8", errors="replace")):
                    a_mano.append(str(archivo.relative_to(RAIZ)))
    assert not a_mano, f"Escriben el nombre a mano en vez de usar nucleo.marca: {a_mano}"


# ---------------------------------------------------------------- 10

def test_10_ningun_parametro_cabecera_ni_dato_del_usuario_cambia_el_nombre(datos, monkeypatch):
    from configuracion.models import Negocio

    Negocio.objects.filter(pk=1).update(nombre="Negocio Ficticio de Prueba")
    contenido = {}
    direccion = cliente(datos.personas["dir"])
    for galleta in ("nombre", "programa", "marca"):
        direccion.cookies[galleta] = OTRO
    sesion = direccion.session
    sesion["nombre"] = OTRO
    sesion["programa"] = OTRO
    sesion.save()
    for nombre, ruta in (
        ("entrada", reverse("entrar")),
        ("inicio", reverse("inicio")),
        ("recibo", reverse("cobros:recibo", args=[datos.recibo.pk])),
        ("ficha de pago", reverse("titulares:ficha_pago", args=[datos.titular.pk])),
        ("licencia", reverse("licencias:estado")),
    ):
        c = cliente() if nombre == "entrada" else direccion
        respuesta = c.get(ruta, EXTERNOS["QUERY"], **EXTERNOS["HEADERS"])
        assert respuesta.status_code == 200, (nombre, respuesta.status_code)
        contenido[nombre] = texto_visible(respuesta.content.decode())
    contenido["entrada con envío"] = texto_visible(
        cliente().post(reverse("entrar"), {"usuario": "nadie", "contrasena": "x", "nombre": OTRO, "programa": OTRO}, **EXTERNOS["HEADERS"]).content.decode()
    )
    alterados = [n for n, t in contenido.items() if dice(t, OTRO)]
    sin_aries = [n for n, t in contenido.items() if not dice(t, NOMBRE)]
    assert not alterados and not sin_aries, f"Nombre alterado desde fuera: {alterados}; sin «{NOMBRE}»: {sin_aries}"
    assert f"{NOMBRE} {actual()}".lower() in contenido["inicio"].lower()


def test_10_el_nombre_sale_escapado(datos, monkeypatch):
    cambiar_nombre(monkeypatch, HOSTIL)
    contenido = paginas(datos)
    texto_plano = contenido.pop("licencia vencida al escribir")
    assert HOSTIL in texto_plano, "El aviso de licencia vencida (texto plano) no usa nucleo.marca.NOMBRE"
    crudos = [n for n, html in contenido.items() if re.search(r'<b id="inyectado">', html, re.I)]
    assert not crudos, f"El nombre salió sin escapar en: {crudos}"
    sin_nombre = [n for n, html in contenido.items() if "zor<b id=\"inyectado\">&baxe" not in texto_visible(html).lower()]
    assert not sin_nombre, f"No muestran el nombre (escapado) en: {sin_nombre}"
