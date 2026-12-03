"""P3, P4 y P5 del contrato 22: el mismo POST dos veces en las pantallas sin el freno general de ficha de envío."""
from http.cookies import SimpleCookie

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from auditoria.models import Evento
from cuentas.models import Usuario
from nucleo import totp
from pruebas.conftest import CONTRASENA, codigo_actual, nuevo_usuario
from pruebas.test_asistente import paso_inicio
from selladas.licencia_autenticador.ayudas import CODIGO_ACTIVACION, poner_central

from .ayudas import CLABE_DATOS, TOKEN, diferencias_de_filas, filas_por_tabla, formulario, formularios

# ---------------------------------------------------------------- P3


@pytest.fixture
def licencias_encendidas(tmp_path, monkeypatch):
    """Como en las selladas de la fase 21: llaves.json propio con una llave de prueba generada al vuelo."""
    import base64
    import json

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from licencias import llaves

    from selladas.licencia_autenticador.ayudas import crudos

    privada = Ed25519PrivateKey.generate()
    ruta = tmp_path / "llaves.json"
    ruta.write_text(json.dumps({"licencias": [base64.b64encode(crudos(privada)).decode()]}), encoding="utf-8")
    monkeypatch.setattr(llaves, "RUTA", ruta)
    return privada


def _errores_mostrados(respuesta):
    from django.contrib.messages import constants

    contexto = respuesta.context or {}
    mensajes = list(contexto.get("messages") or []) if hasattr(contexto, "get") else []
    return [str(m) for m in mensajes if m.level >= constants.ERROR]


@pytest.mark.django_db
def test_p3_licencia_ya_vigente_el_segundo_post_no_llama_a_activar(licencias_encendidas, monkeypatch):
    doble = poner_central(monkeypatch, licencias_encendidas, "activada")
    c = Client()
    ruta = reverse("asistente:licencia")
    assert c.get(ruta).status_code == 200
    datos = {"codigo": CODIGO_ACTIVACION, "token": TOKEN}
    primera = c.post(ruta, datos)
    assert primera.status_code == 302, primera.status_code
    assert len(doble.codigos) == 1, "El primer POST no llegó a activar (la prueba no demostraría nada)"

    segunda = c.post(ruta, datos, follow=True)
    assert segunda.status_code == 200, segunda.status_code
    assert len(doble.codigos) == 1, f"Con la licencia ya vigente el POST repetido volvió a llamar a activar ({len(doble.codigos)} llamadas)"
    assert not _errores_mostrados(segunda), f"El POST repetido mostró error: {_errores_mostrados(segunda)}"
    pagina = segunda.content.decode()
    assert not any("codigo" in f["nombres"] for f in formularios(pagina)), "El POST repetido volvió a pedir el código: no responde como activada"


# ---------------------------------------------------------------- P4

USUARIO = {"usuario": "jefa", "nombre": "Jefa Ficticia", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA}


def _datos_del_paso(c, paso, carpeta):
    """El formulario tal como viene en la pantalla, más datos que crean filas (concepto nuevo, grupos, importes, cuenta, carpeta, usuario)."""
    pagina = c.get(reverse(f"asistente:{paso}"))
    assert pagina.status_code == 200, (paso, pagina.status_code)
    if paso == "inicio":
        return {**paso_inicio(TOKEN, "escuela"), "inventario": "on"}
    if paso == "codigo":
        from configuracion.models import AvanceAsistente
        from cuentas import secretos

        secreto = secretos.leer_del_asistente(AvanceAsistente.objects.get().secreto_cifrado)
        return {"codigo": totp.codigo(secreto, totp.paso_actual())}
    if paso == "marca":
        return {"accion": "colores", "color_principal": "#1F1A4E", "color_acento": "#F58634"}
    datos = formulario(pagina, "ficha_envio")
    extra = {
        "personalizar": {"nuevo_nombre": "Taller de verano", "nuevo_tipo": "recurrente", "nuevo_periodicidad": "anual", "nuevo_aplica_a": "todos", "seguir": "continuar"},
        "grupos": {"por_grupo": "si", "grupo_1": "Grupo norte", "grupo_2": "Grupo sur"},
        "credito": {"da_credito": "si", "limite": "con_limite", "limite_importe": "1500", "lista_adeudos": "on", "lista_dia": "1"},
        "pago": CLABE_DATOS,
        "cortes": {"carpeta_entrega": str(carpeta), "guardada": "on"},
        "usuario": USUARIO,
    }.get(paso, {})
    datos.update(extra)
    if paso == "conceptos":
        datos.update({k: "100" for k in list(datos) if k.startswith("importe_")})
    return datos


PASOS = ("inicio", "marca", "personalizar", "grupos", "conceptos", "credito", "pago", "caja", "reglas", "cortes", "usuario", "codigo")


@pytest.mark.django_db
def test_p4_cada_paso_del_asistente_aguanta_el_mismo_post_dos_veces(tmp_path):
    c = Client()
    fallos = []
    for paso in PASOS:
        carpeta = tmp_path / "cortes"
        carpeta.mkdir(exist_ok=True)
        datos = _datos_del_paso(c, paso, carpeta)
        ruta = reverse(f"asistente:{paso}")
        primera = c.post(ruta, datos)
        assert primera.status_code < 500, (paso, "primer POST", primera.status_code)
        assert primera.status_code == 302, (paso, "el primer POST no avanzó; los datos de la prueba no sirven", primera.content.decode()[:1500])
        con_una = filas_por_tabla()
        segunda = c.post(ruta, datos)
        con_dos = filas_por_tabla()
        if segunda.status_code >= 500:
            fallos.append(f"{paso}: el segundo POST dio {segunda.status_code}")
        cambio = diferencias_de_filas(con_una, con_dos)
        if cambio:
            fallos.append(f"{paso}: el segundo POST cambió filas {cambio}")
    from configuracion.models import Negocio

    assert Negocio.objects.get().configurado, "El recorrido no terminó la instalación"
    assert not fallos, fallos


# ---------------------------------------------------------------- P5


def _foto(c):
    return SimpleCookie(c.cookies.output(header="", sep="\n"))


def _fallidos(usuario):
    usuario.refresh_from_db()
    return usuario.intentos_fallidos, Evento.objects.filter(accion="inicio_sesion_fallido").count()


def _destino(respuesta):
    return respuesta.url if respuesta.status_code in (301, 302, 303) else f"sin redirigir ({respuesta.status_code})"


@pytest.mark.django_db
@pytest.mark.parametrize("pantalla", ["entrar", "entrar_codigo"])
@pytest.mark.parametrize("momento", ["mismo_envio", "tras_la_respuesta"])
def test_p5_entrar_y_codigo_aguantan_el_post_repetido(pantalla, momento, personas, credencial):
    """`mismo_envio`: el doble clic real, la segunda petición sale con las mismas cookies que la primera.
    `tras_la_respuesta`: la segunda sale ya con las cookies que dejó la primera."""
    usuario = nuevo_usuario("ventanilla", personas["op"].rol, con_totp=True)
    c = Client()
    c.cookies[settings.COOKIE_DISPOSITIVO] = credencial
    c.get(reverse("entrar"))
    datos = {"usuario": usuario.usuario, "contrasena": CONTRASENA}
    if pantalla == "entrar_codigo":
        paso = c.post(reverse("entrar"), datos)
        assert _destino(paso) == reverse("entrar_codigo"), _destino(paso)
        datos = {"codigo": codigo_actual(usuario)}
    ruta = reverse(pantalla)
    antes = _foto(c)
    primera = c.post(ruta, datos)
    assert primera.status_code in (302, 303), (pantalla, primera.status_code)
    fallidos = _fallidos(usuario)
    if momento == "mismo_envio":
        c.cookies = antes
    segunda = c.post(ruta, datos)
    assert segunda.status_code < 500, (pantalla, segunda.status_code)
    assert _destino(segunda) == _destino(primera), f"{pantalla} ({momento}): el primero llevó a {_destino(primera)} y el repetido a {_destino(segunda)}"
    assert _fallidos(usuario) == fallidos, f"{pantalla} ({momento}): el POST repetido contó como intento fallido ({fallidos} -> {_fallidos(usuario)})"
