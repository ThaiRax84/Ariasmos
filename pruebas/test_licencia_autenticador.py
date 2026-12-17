import base64
import hashlib
import importlib
import json
import logging
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from actualizaciones import servicios as actualizaciones
from auditoria.models import Evento
from configuracion.models import AvanceAsistente, Negocio, Parametro
from cuentas import recordados
from cuentas import servicios as cuentas
from cuentas.models import Dispositivo, EquipoRecordado, Usuario
from licencias import cliente, llaves, servicios
from licencias.activacion import AMBITO as AMBITO_LICENCIA
from proyecto import fabrica, instancia

from .conftest import CONTRASENA, codigo_actual, configurar, nuevo_usuario
from .conftest import cliente as cliente_web
from .test_asistente import paso_inicio
from .test_licencias import central  # noqa: F401,F811

RAIZ = Path(__file__).resolve().parents[1]
CODIGO = "ABCDE-FGHJK-LMNPQ-RSTUV"
PASOS_BLOQUEADOS = ("asistente:marca", "asistente:personalizar", "asistente:grupos", "asistente:conceptos", "asistente:usuario", "asistente:codigo")


class Activador:
    def __init__(self, central, monkeypatch):
        self.central, self.recibidos, self.resultado = central, [], "activada"
        monkeypatch.setattr(servicios, "activar", self)

    def __call__(self, codigo):
        self.recibidos.append(codigo)
        if self.resultado == "activada":
            servicios.instalar(self.central.licencia())
        return self.resultado


@pytest.fixture
def activador(central, monkeypatch):
    return Activador(central, monkeypatch)


def ficha_y_codigo(codigo=CODIGO, token=None):
    return {"token": token or settings.TOKEN_ASISTENTE, "codigo": codigo}


def test_con_licencias_encendidas_nada_se_abre_hasta_activar_y_el_codigo_no_queda_en_ningun_lado(activador):
    c = Client()
    assert c.get(reverse("asistente:inicio")).url == reverse("asistente:licencia")
    for ruta in PASOS_BLOQUEADOS:
        assert c.get(reverse(ruta)).url == reverse("asistente:licencia")
        assert c.post(reverse(ruta), {"omitir": "1"}).url == reverse("asistente:licencia")
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE)).url == reverse("asistente:licencia")
    assert "Para empezar" in c.get(reverse("asistente:licencia")).content.decode()
    mala = c.post(reverse("asistente:licencia"), ficha_y_codigo(token="equivocado"))
    assert mala.status_code == 200 and not activador.recibidos
    activador.resultado = "sin_conexion"
    pagina = c.post(reverse("asistente:licencia"), ficha_y_codigo()).content.decode()
    assert "No hay internet o no se pudo llegar al servidor de licencias" in pagina and CODIGO not in pagina
    activador.resultado = "activada"
    assert c.post(reverse("asistente:licencia"), {"codigo": CODIGO}).url == reverse("asistente:licencia")
    assert activador.recibidos == [CODIGO, CODIGO]
    assert "Licencia activada" in c.get(reverse("asistente:licencia")).content.decode()
    pagina_inicio = c.get(reverse("asistente:inicio")).content.decode()
    assert 'name="token"' not in pagina_inicio
    assert c.post(reverse("asistente:inicio"), {k: v for k, v in paso_inicio("") .items() if k != "token"}).url == reverse("asistente:marca")
    guardado = json.dumps([e.datos for e in Evento.objects.all()], default=str) + str(dict(c.session)) + str(AvanceAsistente.objects.values())
    assert CODIGO not in guardado


def test_con_licencias_apagadas_el_asistente_no_cambia(db):
    c = Client()
    assert c.get(reverse("asistente:licencia")).url == reverse("asistente:inicio")
    pagina = c.get(reverse("asistente:inicio")).content.decode()
    assert 'name="token"' in pagina and "Licencia" not in pagina
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE)).url == reverse("asistente:marca")
    assert "Tu negocio, paso 2 de 12" in c.get(reverse("asistente:marca")).content.decode()


def test_pantalla_de_licencia_pide_permiso_y_reingreso_y_pasa_el_candado_en_solo_consulta(central, activador):
    roles = configurar("escuela")
    jefa, operadora = nuevo_usuario("jefa", roles["Dirección"]), nuevo_usuario("caja", roles["Operación"])
    assert Client().post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 302
    assert cliente_web(operadora).post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 403
    sin_reingreso = cliente_web(jefa, reingreso=False)
    assert sin_reingreso.get(reverse("licencias:estado")).status_code == 200
    assert reverse("confirmar") in sin_reingreso.post(reverse("licencias:estado"), {"codigo": CODIGO}).url
    assert not activador.recibidos
    web = cliente_web(jefa)
    assert web.post(reverse("licencias:estado"), {"codigo": CODIGO}).url == reverse("licencias:estado")
    assert activador.recibidos == [CODIGO]
    servicios.instalar(central.licencia(dias=1, gracia=0, emitida=central.ahora + timedelta(minutes=1)))
    central.ahora += timedelta(days=3)
    activador.resultado = "rechazada"
    assert web.post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 200
    assert activador.recibidos == [CODIGO, CODIGO]
    assert web.post(reverse("usuario_nuevo"), {}).status_code == 403


def test_valores_de_fabrica_llaves_central_y_repositorio(settings, tmp_path, monkeypatch, db):
    vacio = tmp_path / "llaves.json"
    vacio.write_text('{"licencias": []}')
    monkeypatch.setattr(llaves, "RUTA", vacio)
    publica = base64.b64encode(bytes(range(32))).decode()
    settings.FABRICA = {"licencias": [publica], "central": "https://fabrica.example", "actualizaciones": "dueno/repo"}
    assert llaves.publicas() == (bytes(range(32)),)
    settings.FABRICA = {"licencias": ["no-es-una-llave"]}
    with pytest.raises(ImproperlyConfigured, match="Una llave de licencias no es válida"):
        llaves.publicas()
    settings.FABRICA = {"central": "https://fabrica.example", "actualizaciones": "dueno/repo"}
    settings.CENTRAL_URL = ""
    assert cliente.central() == "https://fabrica.example"
    settings.CENTRAL_URL = "https://propio.example"
    assert cliente.central() == "https://propio.example"
    assert actualizaciones.configuracion().repositorio == "dueno/repo"
    texto = (RAIZ / "sistema" / "instalacion" / "fabrica.json").read_text(encoding="utf-8")
    real = json.loads(texto)
    assert set(real) == {"central", "licencias", "actualizaciones"} and "PRIVATE" not in texto.upper()
    assert all(len(base64.b64decode(llave, validate=True)) == 32 for llave in real["licencias"])


def ajustes_con(monkeypatch, instalacion, de_fabrica):
    monkeypatch.setattr(instancia, "leer", lambda: instalacion)
    monkeypatch.setattr(fabrica, "leer", lambda: de_fabrica)
    monkeypatch.delitem(sys.modules, "proyecto.ajustes", raising=False)
    return importlib.import_module("proyecto.ajustes")


def test_central_url_al_cargar_toma_la_de_fabrica_si_la_instancia_no_trae_una(monkeypatch):
    de_fabrica = {"central": "https://fabrica.example"}
    base = {**instancia.nueva(https=False), "base_datos": ":memory:"}
    assert ajustes_con(monkeypatch, base, de_fabrica).CENTRAL_URL == "https://fabrica.example"
    assert ajustes_con(monkeypatch, {**base, "central": ""}, de_fabrica).CENTRAL_URL == "https://fabrica.example"
    assert ajustes_con(monkeypatch, {**base, "central": "https://propio.example"}, de_fabrica).CENTRAL_URL == "https://propio.example"


@pytest.mark.parametrize(
    "de_fabrica, esperado",
    [
        ("https://github.com/ThaiRax84/Ariasmos-Upd.git", "ThaiRax84/Ariasmos-Upd"),
        ("https://github.com/dueno/repo", "dueno/repo"),
        ("dueno/repo", "dueno/repo"),
        ("https://otro.example/dueno/repo.git", ""),
        ("", ""),
    ],
)
def test_repositorio_de_fabrica_se_normaliza_a_propietario_nombre(settings, db, de_fabrica, esperado):
    settings.FABRICA = {"actualizaciones": de_fabrica}
    assert actualizaciones.configuracion().repositorio == esperado


@pytest.mark.parametrize(
    "contenido",
    [
        "{no es json",
        "[]",
        '{"central": "http://central.example"}',
        '{"central": "https://usuario:clave@central.example"}',
        '{"central": "https://"}',
        '{"central": 7}',
        '{"licencias": "una-llave"}',
        '{"licencias": [1]}',
        '{"actualizaciones": ["a/b"]}',
        '{"otra": "cosa"}',
    ],
)
def test_fabrica_danada_o_con_tipos_malos_arranca_vacia_y_lo_registra(tmp_path, monkeypatch, caplog, contenido):
    archivo = tmp_path / "fabrica.json"
    archivo.write_text(contenido, encoding="utf-8")
    monkeypatch.setattr(fabrica, "RUTA", archivo)
    with caplog.at_level(logging.ERROR, logger=fabrica.__name__):
        assert fabrica.leer() == {}
    assert caplog.records


def test_fabrica_que_falta_arranca_vacia_y_la_real_es_valida(tmp_path, monkeypatch, caplog):
    assert fabrica.leer() == json.loads(fabrica.RUTA.read_text(encoding="utf-8"))
    monkeypatch.setattr(fabrica, "RUTA", tmp_path / "no-existe.json")
    with caplog.at_level(logging.ERROR, logger=fabrica.__name__):
        assert fabrica.leer() == {}
    assert caplog.records


def entrar(c, usuario, recordar=False, desfase=0, contrasena=CONTRASENA):
    c.post(reverse("entrar"), {"usuario": usuario.usuario, "contrasena": contrasena})
    datos = {"codigo": codigo_actual(usuario, desfase)}
    if recordar:
        datos["recordar"] = "on"
    return c.post(reverse("entrar_codigo"), datos)


def equipo_con(c, recordada):
    otro = Client()
    otro.cookies[settings.COOKIE_DISPOSITIVO] = c.cookies[settings.COOKIE_DISPOSITIVO].value
    if recordada is not None:
        otro.cookies[recordados.COOKIE] = recordada
    return otro


def entra_sin_codigo(c, usuario):
    return c.post(reverse("entrar"), {"usuario": usuario.usuario, "contrasena": CONTRASENA}).url == reverse("inicio")


@pytest.fixture
def jefa(roles):
    return nuevo_usuario("jefa", roles["Dirección"], con_totp=True)


def test_equipo_recordado_salta_el_codigo_solo_en_su_usuario_y_su_equipo(jefa, roles):
    c = cliente_web()
    respuesta = entrar(c, jefa, recordar=True)
    galleta = respuesta.cookies[recordados.COOKIE]
    assert respuesta.url == reverse("inicio") and galleta["httponly"] and galleta["samesite"] == "Lax" and galleta["path"] == "/"
    valor = galleta.value
    guardado = EquipoRecordado.objects.get()
    assert guardado.huella == hashlib.sha256(valor.encode()).hexdigest() and valor not in json.dumps([e.datos for e in Evento.objects.all()], default=str)
    assert entra_sin_codigo(equipo_con(c, valor), jefa)
    assert Evento.objects.filter(accion="entrada_equipo_recordado").count() == 1
    sin_reingreso = equipo_con(c, valor)
    entra_sin_codigo(sin_reingreso, jefa)
    assert reverse("confirmar") in sin_reingreso.get(reverse("configuracion:negocio")).url
    otro_usuario = nuevo_usuario("otra", roles["Dirección"], con_totp=True)
    for galletas in (valor + "x", "", valor[::-1]):
        assert entrar_sin_saltar(equipo_con(c, galletas), jefa)
    assert entrar_sin_saltar(equipo_con(c, valor), otro_usuario)
    assert entrar_sin_saltar(cliente_web(), jefa, valor)
    mala = equipo_con(c, valor)
    assert mala.post(reverse("entrar"), {"usuario": "jefa", "contrasena": "equivocada"}).status_code == 200
    jefa.refresh_from_db()
    assert jefa.intentos_fallidos == 1
    EquipoRecordado.objects.update(vence=timezone.now() - timedelta(minutes=1))
    assert entrar_sin_saltar(equipo_con(c, valor), jefa)
    assert EquipoRecordado.objects.count() == 1


def entrar_sin_saltar(c, usuario, galleta=None, contrasena=CONTRASENA):
    if galleta is not None:
        c.cookies[recordados.COOKIE] = galleta
    return c.post(reverse("entrar"), {"usuario": usuario.usuario, "contrasena": contrasena}).url == reverse("entrar_codigo")


def fijar_dias(dias):
    Parametro.objects.update_or_create(clave="autenticador_recordar_dias", defaults={"valor": str(dias)})


def test_parametro_cero_apaga_el_recuerdo_y_bajarlo_acorta_los_vigentes(jefa, roles):
    c = cliente_web()
    c.post(reverse("entrar"), {"usuario": "jefa", "contrasena": CONTRASENA})
    assert "No pedirlo en este equipo por 30 días" in c.get(reverse("entrar_codigo")).content.decode()
    assert c.post(reverse("entrar_codigo"), {"codigo": "000000", "recordar": "on"}).status_code == 200
    assert not EquipoRecordado.objects.exists()
    valor = entrar(c, jefa, recordar=True).cookies[recordados.COOKIE].value
    EquipoRecordado.objects.update(creado=timezone.now() - timedelta(days=10), vence=timezone.now() + timedelta(days=20))
    fijar_dias(90)
    assert entra_sin_codigo(equipo_con(c, valor), jefa)
    fijar_dias(7)
    assert entrar_sin_saltar(equipo_con(c, valor), jefa)
    fijar_dias(0)
    otro = cliente_web()
    otro.post(reverse("entrar"), {"usuario": "jefa", "contrasena": CONTRASENA})
    assert "No pedirlo" not in otro.get(reverse("entrar_codigo")).content.decode()
    EquipoRecordado.objects.all().delete()
    assert recordados.COOKIE not in otro.post(reverse("entrar_codigo"), {"codigo": codigo_actual(jefa, 1), "recordar": "on"}).cookies
    assert not EquipoRecordado.objects.exists()
    sin_autenticador = nuevo_usuario("sinapp", roles["Operación"], con_totp=False)
    assert cliente_web().post(reverse("entrar"), {"usuario": "sinapp", "contrasena": CONTRASENA, "recordar": "on"}).url == reverse("inicio")
    assert not EquipoRecordado.objects.filter(usuario=sin_autenticador).exists()


def con_recuerdo(roles, nombre):
    usuario = nuevo_usuario(nombre, roles["Dirección"], con_totp=True)
    c = cliente_web()
    valor = entrar(c, usuario, recordar=True).cookies[recordados.COOKIE].value
    assert EquipoRecordado.objects.filter(usuario=usuario).count() == 1
    return usuario, c, valor


def sin_recuerdos(usuario, c, valor, contrasena=CONTRASENA):
    assert not EquipoRecordado.objects.filter(usuario=usuario).exists()
    assert entrar_sin_saltar(equipo_con(c, valor), usuario, contrasena=contrasena)


def test_cambios_de_seguridad_borran_los_recuerdos(roles):
    admin = nuevo_usuario("admin", roles["Dirección"], con_totp=True)
    editor = cliente_web(admin)
    nueva = "Otra-contrasena-2026-x"
    contrasena = con_recuerdo(roles, "uno")
    cliente_web(contrasena[0]).post(reverse("contrasena"), {"actual": CONTRASENA, "contrasena1": nueva, "contrasena2": nueva})
    sin_recuerdos(*contrasena, contrasena=nueva)
    reinicio = con_recuerdo(roles, "dos")
    datos = {"nombre": "Dos", "rol": reinicio[0].rol_id, "activo": "on"}
    editor.post(reverse("usuario_editar", args=[reinicio[0].pk]), {**datos, "reiniciar_totp": "on"})
    assert not EquipoRecordado.objects.filter(usuario=reinicio[0]).exists()
    desactivado = con_recuerdo(roles, "tres")
    editor.post(reverse("usuario_editar", args=[desactivado[0].pk]), {"nombre": "Tres", "rol": desactivado[0].rol_id})
    assert not Usuario.objects.get(pk=desactivado[0].pk).activo
    assert not EquipoRecordado.objects.filter(usuario=desactivado[0]).exists()
    revocado = con_recuerdo(roles, "cuatro")
    cuentas.revocar_dispositivo(Dispositivo.objects.get(pk=EquipoRecordado.objects.get(usuario=revocado[0]).dispositivo_id), admin)
    assert not EquipoRecordado.objects.filter(usuario=revocado[0]).exists()


def test_olvidar_equipos_pide_permiso_y_reingreso_y_cada_quien_olvida_los_suyos(roles):
    admin = nuevo_usuario("admin", roles["Dirección"], con_totp=True)
    propio, c_propio, valor_propio = con_recuerdo(roles, "uno")
    ajeno = con_recuerdo(roles, "dos")
    assert cliente_web(nuevo_usuario("caja", roles["Operación"])).post(reverse("olvidar_equipos")).status_code == 403
    assert cliente_web(admin, reingreso=False).post(reverse("olvidar_equipos")).status_code == 302
    assert EquipoRecordado.objects.count() == 2
    assert cliente_web().post(reverse("olvidar_mis_equipos")).status_code == 302 and EquipoRecordado.objects.count() == 2
    assert cliente_web(propio).post(reverse("olvidar_mis_equipos")).url == reverse("contrasena")
    sin_recuerdos(propio, c_propio, valor_propio)
    assert EquipoRecordado.objects.filter(usuario=ajeno[0]).exists()
    assert cliente_web(admin).post(reverse("olvidar_equipos")).status_code == 302
    sin_recuerdos(*ajeno)


def test_recuerdo_vencido_no_se_borra_al_consultarlo_y_se_renueva_al_recordar_de_nuevo(jefa):
    c = cliente_web()
    valor = entrar(c, jefa, recordar=True).cookies[recordados.COOKIE].value
    EquipoRecordado.objects.update(vence=timezone.now() - timedelta(minutes=1))
    assert entrar_sin_saltar(equipo_con(c, valor), jefa)
    assert EquipoRecordado.objects.count() == 1
    nuevo = entrar(equipo_con(c, None), jefa, recordar=True, desfase=1).cookies[recordados.COOKIE].value
    assert EquipoRecordado.objects.count() == 1 and entra_sin_codigo(equipo_con(c, nuevo), jefa)


def test_entrar_por_equipo_recordado_borra_el_paso_pendiente_del_codigo(jefa):
    c = cliente_web()
    valor = entrar(c, jefa, recordar=True).cookies[recordados.COOKIE].value
    otro = equipo_con(c, None)
    assert otro.post(reverse("entrar"), {"usuario": "jefa", "contrasena": CONTRASENA}).url == reverse("entrar_codigo")
    assert "pendiente_codigo" in otro.session
    otro.cookies[recordados.COOKIE] = valor
    assert otro.post(reverse("entrar"), {"usuario": "jefa", "contrasena": CONTRASENA}).url == reverse("inicio")
    assert "pendiente_codigo" not in otro.session and "pendiente_codigo_en" not in otro.session


def test_toda_ruta_del_asistente_sin_licencia_redirige_directo_a_licencia(activador):
    c = Client()
    rutas = [e for e in ("revisar", "inicio", "personalizar", "grupos", "conceptos", "marca", "credito", "pago", "caja", "reglas", "cortes", "usuario", "codigo")]
    for nombre in rutas:
        for metodo in (c.get, c.post):
            respuesta = metodo(reverse(f"asistente:{nombre}"))
            assert (respuesta.status_code, respuesta.url) == (302, reverse("asistente:licencia")), nombre
    assert not AvanceAsistente.objects.exists() and not activador.recibidos


def test_la_banda_avisa_por_activar_gracia_y_solo_consulta_segun_el_permiso(central, roles):
    jefa, caja = nuevo_usuario("jefa", roles["Dirección"]), nuevo_usuario("caja", roles["Operación"])
    enlace = f'href="{reverse("licencias:estado")}"'
    con_permiso, sin_permiso = cliente_web(jefa), cliente_web(caja)
    pagina = con_permiso.get(reverse("inicio")).content.decode()
    assert "Activa tu licencia. Quedan" in pagina and enlace in pagina
    assert "Activa tu licencia" not in sin_permiso.get(reverse("inicio")).content.decode()
    servicios.instalar(central.licencia(dias=1, gracia=5, emitida=central.ahora + timedelta(minutes=1)))
    central.ahora += timedelta(days=3)
    assert enlace in con_permiso.get(reverse("inicio")).content.decode()
    pagina = sin_permiso.get(reverse("inicio")).content.decode()
    assert "La licencia ya venció" in pagina and enlace not in pagina
    central.ahora += timedelta(days=10)
    assert "solo permite consultar" in sin_permiso.get(reverse("inicio")).content.decode()
    assert enlace in con_permiso.get(reverse("inicio")).content.decode()


def test_se_puede_activar_en_solo_consulta_desde_el_asistente_y_olvidar_los_propios(central, activador, roles):
    servicios.instalacion()
    central.ahora += timedelta(days=30)
    assert not servicios.permite_escribir()
    assert cliente_web(nuevo_usuario("caja", roles["Operación"])).post(reverse("olvidar_mis_equipos")).status_code == 302
    Negocio.objects.update(configurado=False)
    assert Client().post(reverse("asistente:licencia"), ficha_y_codigo()).status_code != 403
    assert activador.recibidos == [CODIGO]


def test_agotar_los_intentos_de_activar_no_bloquea_el_inicio_de_sesion(activador, jefa):
    cache.clear()
    Parametro.objects.update_or_create(clave="intentos_por_equipo_cada_5_minutos", defaults={"valor": "3"})
    activador.resultado = "rechazada"
    Negocio.objects.update(configurado=False)
    c = cliente_web()
    estados = [c.post(reverse("asistente:licencia"), ficha_y_codigo()).status_code for _ in range(5)]
    assert estados[-1] == 429 and len(activador.recibidos) == 3
    assert c.post(reverse("entrar"), {"usuario": "jefa", "contrasena": CONTRASENA}).status_code == 302


def test_el_freno_de_activar_con_ficha_valida_no_se_reinicia_al_cambiar_de_equipo(activador, jefa):
    cache.clear()
    Parametro.objects.update_or_create(clave="intentos_por_equipo_cada_5_minutos", defaults={"valor": "3"})
    activador.resultado = "rechazada"
    Negocio.objects.update(configurado=False)
    for _ in range(4):
        Client().post(reverse("asistente:licencia"), ficha_y_codigo(token="equivocado"))
    assert not activador.recibidos and cache.get(f"{AMBITO_LICENCIA}-instalacion") is None
    c = Client()
    estados = []
    for _ in range(5):
        c.cookies.pop(settings.COOKIE_DISPOSITIVO, None)
        estados.append(c.post(reverse("asistente:licencia"), ficha_y_codigo()).status_code)
    assert estados[-2:] == [429, 429] and len(activador.recibidos) == 3
    ajeno = Client().post(reverse("asistente:licencia"), ficha_y_codigo(token="equivocado"))
    assert ajeno.status_code == 200


def test_la_banda_usa_la_cache_un_minuto_se_renueva_al_activar_y_el_candado_no_la_usa(central, roles, monkeypatch):
    cache.clear()
    jefa = nuevo_usuario("jefa", roles["Dirección"])
    web = cliente_web(jefa)
    assert "Activa tu licencia" in web.get(reverse("inicio")).content.decode()
    servicios.instalar(central.licencia(dias=30, gracia=5, emitida=central.ahora + timedelta(minutes=1)))
    assert "Activa tu licencia" not in web.get(reverse("inicio")).content.decode()
    cache.clear()
    calculos = []
    original = servicios.situacion
    monkeypatch.setattr(servicios, "situacion", lambda: calculos.append(1) or original())
    assert web.get(reverse("inicio")).status_code == 200
    assert web.get(reverse("inicio")).status_code == 200
    assert len(calculos) == 1
    assert web.post(reverse("usuario_nuevo"), {}).status_code != 403
    assert len(calculos) == 2
    web.post(reverse("usuario_nuevo"), {})
    assert len(calculos) == 3
    central.ahora += timedelta(days=60)
    assert "solo permite consultar" in web.get(reverse("inicio")).content.decode()
    servicios.instalar(central.licencia(dias=90, gracia=5, emitida=central.ahora + timedelta(minutes=1)))
    assert "solo permite consultar" not in web.get(reverse("inicio")).content.decode()


def test_un_central_invalido_en_fabrica_conserva_las_llaves_y_lo_demas(tmp_path, monkeypatch, caplog):
    llave = base64.b64encode(bytes(32)).decode()
    archivo = tmp_path / "fabrica.json"
    monkeypatch.setattr(fabrica, "RUTA", archivo)
    for central_malo in (" https://c.example", "https://c .example", "https://c.example:99999", "http://c.example", "https://u:p@c.example", "https://"):
        archivo.write_text(json.dumps({"central": central_malo, "licencias": [llave], "actualizaciones": "dueno/repo"}), encoding="utf-8")
        with caplog.at_level(logging.ERROR, logger=fabrica.__name__):
            assert fabrica.leer() == {"licencias": [llave], "actualizaciones": "dueno/repo"}, central_malo
    assert caplog.records
    archivo.write_text(json.dumps({"central": "https://c.example:8443", "licencias": 5, "actualizaciones": "dueno/repo"}), encoding="utf-8")
    assert fabrica.leer() == {"central": "https://c.example:8443", "actualizaciones": "dueno/repo"}
