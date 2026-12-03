import re
from pathlib import Path

from django.conf import settings
from django.test import Client
from django.urls import reverse

from banco.models import CuentaBancaria
from caja.models import Denominacion
from cobros.models import ConceptoCobro, ReglaRecargo
from configuracion.models import Negocio, Parametro
from cortes.models import TIPOS, Destino, ReglaDestino
from cuentas import secretos
from cuentas.models import Usuario
from nucleo import totp
from tarifas.models import TarifaAgrupacion
from titulares.models import Agrupacion

from .conftest import CONTRASENA, cliente, codigo_actual, configurar, nuevo_usuario
from .test_activacion import activar, crear_cuenta
from .test_asistente import paso_inicio, secreto_del_asistente
from .test_fabrica import formulario
from .test_licencia_autenticador import CODIGO, activador, ficha_y_codigo  # noqa: F401,F811
from .test_licencias import central  # noqa: F401

RAIZ = Path(__file__).resolve().parents[1]
JS = RAIZ / "sistema" / "estaticos" / "js"


def test_licencia_ya_vigente_no_vuelve_a_activar(activador):  # noqa: F811
    c = Client()
    assert c.post(reverse("asistente:licencia"), ficha_y_codigo()).url == reverse("asistente:licencia")
    assert activador.recibidos == [CODIGO]
    repetido = c.post(reverse("asistente:licencia"), ficha_y_codigo())
    assert repetido.status_code == 200 and activador.recibidos == [CODIGO]
    assert "Licencia activada" in repetido.content.decode() and "no se pudo" not in repetido.content.decode()


def _huella():
    return tuple(modelo.objects.count() for modelo in (ConceptoCobro, ReglaRecargo, Agrupacion, TarifaAgrupacion, CuentaBancaria, Denominacion, Usuario, Destino, ReglaDestino, Parametro))


def _enviar_dos_veces(c, paso, ajustes):
    ruta = reverse(f"asistente:{paso}")
    pagina = c.get(ruta)
    assert pagina.status_code == 200, paso
    datos = {**formulario(pagina, "ficha_envio"), **ajustes}
    primera = c.post(ruta, datos)
    assert primera.status_code == 302, (paso, primera.context["formulario"].errors)
    despues = _huella()
    segunda = c.post(ruta, datos)
    assert segunda.status_code < 500, paso
    assert _huella() == despues, paso
    return primera


def test_cada_paso_del_asistente_aguanta_el_mismo_post_dos_veces(db, tmp_path):
    c = Client()
    datos = paso_inicio(settings.TOKEN_ASISTENTE, "generico")
    assert c.post(reverse("asistente:inicio"), datos).status_code == 302
    assert c.post(reverse("asistente:inicio"), datos).status_code == 302
    assert Parametro.objects.count() and ConceptoCobro.objects.count()
    Denominacion.objects.all().delete()
    nueva = {"nuevo_nombre": "Cuota anual", "nuevo_tipo": "unico", "seguir": "continuar"}
    _enviar_dos_veces(c, "marca", {"omitir": "1"})
    _enviar_dos_veces(c, "personalizar", nueva)
    _enviar_dos_veces(c, "grupos", {"por_grupo": "si", "grupo_1": "Mañana", "grupo_2": "Tarde"})
    precios = {f"importe_{concepto.pk}": "100" for concepto in ConceptoCobro.objects.all()}
    precios.update({f"importe_{concepto.pk}_{grupo.pk}": "120" for concepto in ConceptoCobro.objects.all() for grupo in Agrupacion.objects.all()})
    _enviar_dos_veces(c, "conceptos", precios)
    _enviar_dos_veces(c, "credito", {"omitir": "1"})
    _enviar_dos_veces(c, "pago", {"clabe": "002010077777777771", "beneficiario": "Mi negocio SA", "referencia_en": "ambos", "contacto_dudas": "55 1234 5678"})
    _enviar_dos_veces(c, "caja", {"moneda-denominaciones": "1000, 500, 200, 100, 50"})
    _enviar_dos_veces(c, "reglas", {"omitir": "1"})
    _enviar_dos_veces(c, "cortes", {"carpeta_entrega": str(tmp_path), "guardada": "on"})
    assert Destino.objects.count() == 1 and ReglaDestino.objects.count() == len(TIPOS)
    otra = tmp_path / "otra"
    otra.mkdir()
    _enviar_dos_veces(c, "cortes", {"carpeta_entrega": str(otra), "guardada": "on"})
    assert Destino.objects.get().ruta == str(otra) and ReglaDestino.objects.count() == len(TIPOS)
    _enviar_dos_veces(c, "cortes", {"carpeta_entrega": "", "guardada": "on"})
    assert Destino.objects.get().activo is False
    _enviar_dos_veces(c, "cortes", {"carpeta_entrega": str(tmp_path), "guardada": "on"})
    assert (Destino.objects.get().ruta, Destino.objects.get().activo) == (str(tmp_path), True)
    _enviar_dos_veces(c, "usuario", {"usuario": "jefa", "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    codigo = {"codigo": totp.codigo(secreto_del_asistente(), totp.paso_actual())}
    assert c.post(reverse("asistente:codigo"), codigo).url == reverse("primeros_pasos")
    assert c.post(reverse("asistente:codigo"), codigo).status_code < 500
    assert Usuario.objects.get(usuario="jefa").intentos_fallidos == 0


def test_entrar_y_entrar_codigo_con_el_post_repetido_llevan_al_mismo_destino(roles):
    sin = nuevo_usuario("sinclave", roles["Operación"], con_totp=False)
    c = cliente()
    credenciales = {"usuario": "sinclave", "contrasena": CONTRASENA}
    primero = c.post(reverse("entrar"), credenciales)
    assert primero.url == reverse("inicio")
    assert c.post(reverse("entrar"), credenciales).url == primero.url

    con = nuevo_usuario("conclave", roles["Dirección"], con_totp=True)
    c = cliente()
    c.get(reverse("entrar") + "?siguiente=" + reverse("titulares:lista"))
    assert c.post(reverse("entrar"), {"usuario": "conclave", "contrasena": CONTRASENA}).url == reverse("entrar_codigo")
    codigo = {"codigo": codigo_actual(con)}
    primero = c.post(reverse("entrar_codigo"), codigo)
    assert primero.url == reverse("titulares:lista")
    assert "siguiente_tras_entrar" not in c.session
    for ruta in ("entrar_codigo", "entrar"):
        assert c.post(reverse(ruta), codigo if ruta == "entrar_codigo" else {"usuario": "conclave", "contrasena": CONTRASENA}).url == reverse("inicio")
    for persona in (sin, con):
        persona.refresh_from_db()
        assert persona.intentos_fallidos == 0


def test_activar_cuenta_con_el_post_repetido_no_cuenta_fallos(personas, roles):
    sin, codigo = crear_cuenta(personas["dir"], "nueva", roles["Operación"])
    c = cliente()
    primero = activar(c, "nueva", codigo)
    assert primero.url == reverse("inicio")
    assert activar(c, "nueva", codigo).url == primero.url

    con, codigo = crear_cuenta(personas["dir"], "supnueva", roles["Supervisión"])
    secretos.guardar(con, totp.generar_secreto())
    Usuario.objects.filter(pk=con.pk).update(totp_confirmado=True)
    c = cliente()
    primero = activar(c, "supnueva", codigo)
    assert primero.url == reverse("entrar_codigo")
    segundo = activar(c, "supnueva", codigo)
    assert segundo.url == primero.url
    for persona in (sin, con):
        persona.refresh_from_db()
        assert persona.intentos_fallidos == 0


def test_los_envios_pasan_por_un_solo_ayudante_y_toda_pantalla_con_post_lo_carga(db):
    for archivo in sorted(JS.glob("*.js")):
        directos = re.findall(r"(?<!request)\.submit\(", archivo.read_text(encoding="utf-8"))
        assert len(directos) == (1 if archivo.name == "sistema.js" else 0), archivo.name
    assert ".disabled = true" not in (JS / "sistema.js").read_text(encoding="utf-8")

    instalador = Client()
    _carga_el_bloqueo(instalador.get(reverse("asistente:inicio")).content.decode(), "asistente:inicio")
    instalador.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    for ruta in ("asistente:marca", "asistente:personalizar", "asistente:grupos", "asistente:conceptos", "asistente:credito", "asistente:pago", "asistente:caja", "asistente:reglas", "asistente:cortes", "asistente:usuario"):
        _carga_el_bloqueo(instalador.get(reverse(ruta)).content.decode(), ruta)
    Negocio.objects.update(configurado=True)
    for ruta in ("entrar", "activar"):
        _carga_el_bloqueo(cliente().get(reverse(ruta)).content.decode(), ruta)
    dentro = cliente(nuevo_usuario("direccion", configurar("generico")["Dirección"]))
    for ruta in ("inicio", "caja:inicio", "titulares:nuevo", "mensajes:panel", "configuracion:caja", "cobros:buscar"):
        _carga_el_bloqueo(dentro.get(reverse(ruta)).content.decode(), ruta)


def _carga_el_bloqueo(pagina, ruta):
    assert "js/sistema.js" in pagina, ruta
    for atributos, cuerpo in re.findall(r"<form\b([^>]*)>(.*?)</form>", pagina, re.S):
        if re.search(r'method="post"', atributos, re.I):
            asociado = re.search(r'id="([^"]+)"', atributos)
            fuera = asociado and f'form="{asociado.group(1)}"' in pagina
            assert re.search(r'<button(?![^>]*type="(?:button|reset)")|type="submit"', cuerpo) or fuera, ruta


def test_entrar_codigo_sin_paso_pendiente_va_a_inicio_sin_tocar_la_sesion_ni_contar_intento(roles):
    persona = nuevo_usuario("conclave", roles["Dirección"], con_totp=True)
    c = cliente()
    antes = dict(c.session)
    for metodo in (c.get, c.post):
        respuesta = metodo(reverse("entrar_codigo"), {"codigo": codigo_actual(persona)} if metodo == c.post else {})
        assert respuesta.url == reverse("inicio")
        assert not respuesta.cookies.get(settings.SESSION_COOKIE_NAME)
    assert dict(c.session) == antes
    persona.refresh_from_db()
    assert persona.intentos_fallidos == 0
