"""Ataques C1–C4 del contrato 21 (licencia como primer paso y valores de fábrica)."""
import base64
import importlib.util
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from django.urls import reverse

from auditoria.models import Evento
from configuracion.models import AvanceAsistente
from cuentas.models import PermisoRol
from licencias import llaves, politica, servicios
from licencias.middleware import CABECERA
from licencias.models import Instalacion
from pruebas.conftest import cliente
from pruebas.test_asistente import paso_inicio

from .ayudas import (
    CODIGO_ACTIVACION,
    crudos,
    filas_de_todas_las_tablas,
    formas_del_codigo,
    poner_central,
    sesiones_decodificadas,
)

TOKEN = settings.TOKEN_ASISTENTE
PASOS_PROTEGIDOS = ("inicio", "revisar", "marca", "personalizar", "grupos", "conceptos", "credito", "pago", "caja", "reglas", "cortes", "usuario", "codigo")
DATOS_POST = {
    "inicio": paso_inicio(TOKEN),
    "marca": {"color_principal": "#1F1A4E", "color_acento": "#F58634"},
    "personalizar": {"seguir": "1"},
    "grupos": {"por_grupo": "no"},
    "conceptos": {"seguir": "1"},
    "credito": {"se_da_credito": "no"},
    "pago": {"clabe": "002 010 07777777777 1", "beneficiario": "Mi negocio SA", "referencia_en": "ambos", "contacto_dudas": "55 1234 5678"},
    "caja": {"seguir": "1"},
    "reglas": {"texto_consentimiento": "Texto que no debe guardarse"},
    "cortes": {"guardada": "on"},
    "usuario": {"usuario": "intrusa", "nombre": "Intrusa", "contrasena1": "Contrasena-de-prueba-2026", "contrasena2": "Contrasena-de-prueba-2026"},
    "codigo": {"codigo": "123456"},
}
# Lo que el middleware o el propio candado tocan en cualquier petición; no cuenta como «guardar» un paso.
NO_CUENTAN = ("django_session", "auditoria_", "cuentas_dispositivo", "licencias_instalacion")
RESULTADOS = ("activada", "pago_pendiente", "rechazada", "sin_conexion", "llaves")


def licencia_paso():
    return reverse("asistente:licencia")


def activar_en_asistente(c, codigo=CODIGO_ACTIVACION):
    # El contrato pide para este paso lo mismo que pide hoy «inicio» (el token del instalador): se manda también.
    return c.post(licencia_paso(), {"codigo": codigo, "token": TOKEN})


# ---------------------------------------------------------------- C1


@pytest.mark.django_db
def test_c1_con_licencias_encendidas_y_sin_licencia_ningun_paso_abre_ni_guarda(encender, monkeypatch, tmp_path):
    from configuracion.models import Negocio

    # Instalación nueva: hasta el token correcto en «inicio» regresa a la licencia y no crea nada.
    apagadas = llaves.RUTA
    encender()
    nueva = Client()
    primera = nueva.get(reverse("asistente:inicio"))
    assert primera.status_code == 302 and primera.url == licencia_paso(), "Con licencias encendidas «inicio» no regresa al paso «licencia»"
    respuesta = nueva.post(reverse("asistente:inicio"), paso_inicio(TOKEN))
    assert respuesta.status_code == 302 and respuesta.url == licencia_paso()
    assert not AvanceAsistente.objects.exists() and not Negocio.objects.exists()
    monkeypatch.setattr(llaves, "RUTA", apagadas)

    c = Client()
    # Instalación a medias hecha con licencias apagadas: el equipo queda autorizado en el asistente.
    assert c.post(reverse("asistente:inicio"), paso_inicio(TOKEN)).url == reverse("asistente:marca")
    privada = encender()
    assert servicios.situacion().estado == "por_activar"
    antes = filas_de_todas_las_tablas(excepto=NO_CUENTAN)
    fallos = []
    for paso in PASOS_PROTEGIDOS:
        ruta = reverse(f"asistente:{paso}")
        for metodo, respuesta in (("GET", c.get(ruta)), ("POST", c.post(ruta, DATOS_POST.get(paso, {})))):
            if respuesta.status_code != 302 or respuesta.url != licencia_paso():
                fallos.append((paso, metodo, respuesta.status_code, getattr(respuesta, "url", "")))
    assert not fallos, f"Pasos que no regresan al paso «licencia»: {fallos}"
    assert filas_de_todas_las_tablas(excepto=NO_CUENTAN) == antes, "Un paso guardó datos sin licencia vigente"
    assert c.get(licencia_paso()).status_code == 200

    # Control: con la licencia ya activada el asistente sigue donde iba.
    doble = poner_central(monkeypatch, privada, "activada")
    activar_en_asistente(c)
    assert doble.codigos and servicios.situacion().estado == "vigente"
    assert c.get(reverse("asistente:marca")).status_code == 200


@pytest.mark.django_db
def test_c1_con_licencias_apagadas_el_asistente_funciona_como_hoy():
    assert servicios.situacion().estado == "libre"
    c = Client()
    pagina = c.get(reverse("asistente:inicio"))
    assert pagina.status_code == 200
    html = pagina.content.decode()
    assert "Para empezar" not in html and "Activa tu licencia" not in html, "El paso «licencia» aparece en el avance con licencias apagadas"
    paso_licencia = c.get(licencia_paso())
    assert paso_licencia.status_code in (302, 404), "Con licencias apagadas el paso «licencia» no debe existir para el usuario"
    respuesta = c.post(reverse("asistente:inicio"), paso_inicio(TOKEN))
    assert respuesta.status_code == 302 and respuesta.url == reverse("asistente:marca")


# ---------------------------------------------------------------- C2


def _rastro_del_codigo(respuestas):
    lugares = []
    formas = formas_del_codigo()
    textos = {
        "sesión": " ".join(sesiones_decodificadas()),
        "bitácora": " ".join(repr(fila) for fila in Evento.objects.values()),
        "AvanceAsistente": " ".join(repr(fila) for fila in AvanceAsistente.objects.values()),
        "HTML": " ".join(r.content.decode(errors="replace") for r in respuestas),
    }
    for lugar, texto in textos.items():
        if any(forma in texto for forma in formas):
            lugares.append(lugar)
    return lugares


def _seguir(c, respuesta):
    respuestas = [respuesta]
    if respuesta.status_code == 302:
        respuestas.append(c.get(respuesta.url))
    return respuestas


def _con_resultado(resultado, encender, monkeypatch, tmp_path):
    privada = encender()
    if resultado == "llaves":
        llaves.RUTA.write_text(json.dumps({"licencias": ["no-es-una-llave"]}), encoding="utf-8")
    return poner_central(monkeypatch, privada, resultado)


@pytest.mark.django_db
@pytest.mark.parametrize("pantalla", ["asistente", "licencias:estado"])
@pytest.mark.parametrize("resultado", RESULTADOS)
def test_c2_el_codigo_no_queda_en_ningun_lado(pantalla, resultado, encender, monkeypatch, tmp_path, request):
    doble = _con_resultado(resultado, encender, monkeypatch, tmp_path)
    if pantalla == "asistente":
        c = Client()
        c.get(licencia_paso())
        respuestas = _seguir(c, activar_en_asistente(c))
    else:
        personas = request.getfixturevalue("personas")
        PermisoRol.objects.get_or_create(rol=personas["dir"].rol, permiso="administrar_licencia")
        c = cliente(personas["dir"])
        respuestas = _seguir(c, c.post(reverse("licencias:estado"), {"codigo": CODIGO_ACTIVACION}))
    if resultado != "llaves":
        assert doble.codigos, f"{pantalla} no llamó a activar con el resultado {resultado}"
    rastro = _rastro_del_codigo(respuestas)
    assert not rastro, f"{pantalla}, «{resultado}»: el código quedó en {rastro}"


# ---------------------------------------------------------------- C3


@pytest.fixture
def con_y_sin_permiso(personas):
    PermisoRol.objects.get_or_create(rol=personas["dir"].rol, permiso="administrar_licencia")
    PermisoRol.objects.filter(rol=personas["sup"].rol, permiso="administrar_licencia").delete()
    return personas["dir"], personas["sup"]


@pytest.mark.django_db
def test_c3_sin_sesion_sin_permiso_o_sin_reingreso_no_se_llama_a_activar(central, monkeypatch, con_y_sin_permiso):
    con_permiso, sin_permiso = con_y_sin_permiso
    doble = poner_central(monkeypatch, central, "activada")
    ruta = reverse("licencias:estado")
    casos = {
        "sin sesión": cliente(),
        "sin administrar_licencia": cliente(sin_permiso),
        "sin reingreso": cliente(con_permiso, reingreso=False),
    }
    for caso, c in casos.items():
        respuesta = c.post(ruta, {"codigo": CODIGO_ACTIVACION})
        assert not doble.codigos, f"{caso}: el POST llegó a activar"
        assert respuesta.status_code in (302, 403), (caso, respuesta.status_code)
    assert casos["sin reingreso"].post(ruta, {"codigo": CODIGO_ACTIVACION}).url.startswith(reverse("confirmar"))
    assert servicios.situacion().estado == "por_activar"

    # Control: con permiso y reingreso sí llega.
    cliente(con_permiso).post(ruta, {"codigo": CODIGO_ACTIVACION})
    assert doble.codigos and servicios.situacion().estado == "vigente"


@pytest.mark.django_db
def test_c3_en_solo_consulta_la_activacion_pasa_el_candado_y_lo_demas_no(central, monkeypatch, con_y_sin_permiso):
    con_permiso, sin_permiso = con_y_sin_permiso
    servicios.instalacion()
    Instalacion.objects.update(primer_arranque=Instalacion.objects.get().primer_arranque - timedelta(days=politica.DIAS_PARA_ACTIVAR + 5))
    assert servicios.situacion().estado == "solo_consulta"
    c = cliente(con_permiso)

    bloqueada = c.post(reverse("usuario_nuevo"), {"usuario": "nueva", "nombre": "Nueva", "rol": con_permiso.rol_id})
    assert bloqueada.status_code == 403 and bloqueada.get(CABECERA) == "solo-consulta"

    pantalla = c.get(reverse("licencias:estado"))
    assert pantalla.status_code == 200
    doble = poner_central(monkeypatch, central, "activada")
    for intruso in (cliente(), cliente(sin_permiso), cliente(con_permiso, reingreso=False)):
        intruso.post(reverse("licencias:estado"), {"codigo": CODIGO_ACTIVACION})
    assert not doble.codigos and servicios.situacion().estado == "solo_consulta"
    respuesta = c.post(reverse("licencias:estado"), {"codigo": CODIGO_ACTIVACION})
    assert respuesta.get(CABECERA) != "solo-consulta", "El candado bloqueó la activación en solo consulta"
    assert doble.codigos, "En solo consulta el POST con permiso no llegó a activar"
    assert servicios.situacion().estado == "vigente"


# ---------------------------------------------------------------- C4


def _b64(privada):
    return base64.b64encode(crudos(privada)).decode()


def _fabrica(licencias):
    return {"central": "https://central.invalid", "licencias": licencias, "actualizaciones": "https://example.invalid/repo.git"}


@pytest.mark.django_db
def test_c4_llaves_de_fabrica_si_llaves_json_esta_vacio_y_la_mal_formada_falla_igual(settings, tmp_path, monkeypatch):
    de_fabrica, propia = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    ruta = tmp_path / "llaves.json"
    monkeypatch.setattr(llaves, "RUTA", ruta)
    settings.FABRICA = _fabrica([_b64(de_fabrica)])

    ruta.write_text(json.dumps({"licencias": []}), encoding="utf-8")
    assert llaves.publicas() == (crudos(de_fabrica),)
    assert servicios.situacion().estado == "por_activar"

    ruta.write_text(json.dumps({"licencias": [_b64(propia)]}), encoding="utf-8")
    assert llaves.publicas() == (crudos(propia),)

    settings.FABRICA = {}
    ruta.write_text(json.dumps({"licencias": []}), encoding="utf-8")
    assert llaves.publicas() == ()
    assert servicios.situacion().estado == "libre"

    for mala in ("no-es-una-llave", base64.b64encode(b"corta").decode(), 12345):
        _mal_formada(mala, settings, ruta)


def _mal_formada(mala, settings, ruta):
    settings.FABRICA = {}
    ruta.write_text(json.dumps({"licencias": [mala]}), encoding="utf-8")
    with pytest.raises(ImproperlyConfigured) as de_hoy:
        llaves.publicas()

    ruta.write_text(json.dumps({"licencias": []}), encoding="utf-8")
    settings.FABRICA = _fabrica([mala])
    with pytest.raises(ImproperlyConfigured) as de_fabrica:
        llaves.publicas()
    assert str(de_fabrica.value) == str(de_hoy.value)
    situacion = servicios.situacion()
    assert (situacion.estado, situacion.motivo) == ("solo_consulta", "llaves")
    assert servicios.activar(CODIGO_ACTIVACION) == "llaves"


def _ajustes_con(tmp_path, monkeypatch, **extra):
    carpeta = tmp_path / "instancia"
    carpeta.mkdir(parents=True)
    datos = {
        "clave_django": "clave-django-de-prueba-solo-para-la-sellada-0123456789",
        "clave_matricula": "00" * 32,
        "clave_auditoria": "11" * 32,
        "clave_secretos": "22" * 32,
        "clave_respaldo": "33" * 32,
        "base_datos": str(carpeta / "base.sqlite3"),
        "https": False,
        **extra,
    }
    (carpeta / "configuracion.json").write_text(json.dumps(datos), encoding="utf-8")
    monkeypatch.setenv("COBRO_INSTANCIA", str(carpeta))
    import proyecto

    ruta = Path(proyecto.__file__).with_name("ajustes.py")
    especificacion = importlib.util.spec_from_file_location("proyecto._ajustes_sellada_21", ruta)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def test_c4_central_propio_manda_y_fabrica_json_solo_tiene_datos_publicos(tmp_path, monkeypatch):
    _fabrica_solo_publica()
    fabrica = json.loads(_ruta_fabrica().read_text(encoding="utf-8"))
    propio = _ajustes_con(tmp_path / "a", monkeypatch, central="https://central.propia.invalid")
    assert propio.CENTRAL_URL == "https://central.propia.invalid"
    sin_central = _ajustes_con(tmp_path / "b", monkeypatch)
    assert sin_central.CENTRAL_URL == fabrica["central"]


def _ruta_fabrica():
    return Path(servicios.__file__).resolve().parents[1] / "instalacion" / "fabrica.json"


def _fabrica_solo_publica():
    ruta = _ruta_fabrica()
    assert ruta.exists(), f"No existe {ruta}"
    texto = ruta.read_text(encoding="utf-8")
    assert json.loads(texto) == {
        "central": "https://central.atharaxia.com",
        "licencias": ["TNoHeI2kOH9YB7RzvWTt5QYXiU50EIqPpNBEjnWTtI8="],
        "actualizaciones": "https://github.com/ThaiRax84/Ariasmos-Upd.git",
    }
    assert not re.search(r"PRIVATE|privad|secret|token|codigo|código|password|contrase", texto, re.I)
    # Nada con la forma de un código de activación de Central (20 caracteres de su alfabeto, con o sin guiones).
    alfabeto = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    assert not re.search(rf"(?<![A-Za-z0-9+/])[{alfabeto}]{{5}}-?[{alfabeto}]{{5}}-?[{alfabeto}]{{5}}-?[{alfabeto}]{{5}}(?![A-Za-z0-9+/=])", texto)
