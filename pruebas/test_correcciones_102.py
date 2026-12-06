import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import reverse

from cobros.formularios import CampoImporte
from cobros.models import Cargo, ConceptoCobro
from configuracion.models import Parametro
from cuentas.models import Dispositivo
from licencias import servicios as licencias
from licencias.models import Instalacion
from proyecto import instancia

from .conftest import cliente, configurar, nuevo_usuario
from .test_arqueo_y_piezas import _cobrar, _propuesta, _turno_con_piezas, base  # noqa: F401

RAIZ = Path(__file__).resolve().parents[1]
MENSAJE_COMA = "Escribe el importe con punto para los centavos, por ejemplo 1,500.50."
ENTRADAS = [
    ("150,50", 15050), ("12,5", 1250), ("1,500", 150000), ("1,500.5", 150050), ("12,345,678.90", 1234567890),
    ("1500.50", 150050), ("1500", 150000), ("$1,234.56", 123456),
    ("1.500,50", None), ("1,50,00", None), ("15,0000", None), (",50", None), ("1,,5", None),
]


@pytest.mark.parametrize("texto,centavos", ENTRADAS)
def test_el_campo_de_dinero_aplica_la_regla_de_la_coma(texto, centavos):
    campo = CampoImporte()
    if centavos is None:
        with pytest.raises(Exception) as error:
            campo.clean(texto)
        assert MENSAJE_COMA in str(error.value)
    else:
        assert campo.clean(texto) == centavos


def test_la_coma_en_un_cargo_manual_guarda_lo_correcto_o_rechaza_sin_guardar(base):  # noqa: F811
    personas, ana = base
    Parametro.objects.update_or_create(clave="se_da_credito", defaults={"valor": "1"})
    concepto = ConceptoCobro.objects.get(nombre="Libros")
    sup = cliente(personas["sup"])
    ruta = reverse("cobros:cargo_manual", args=[ana.pk])
    antes = Cargo.objects.count()
    malo = sup.post(ruta, {"concepto": concepto.pk, "cantidad": 1, "importe_unitario": "1.500,50"})
    assert malo.status_code == 200 and MENSAJE_COMA in malo.content.decode() and Cargo.objects.count() == antes
    bueno = sup.post(ruta, {"concepto": concepto.pk, "cantidad": 1, "importe_unitario": "150,50"})
    assert bueno.status_code == 302
    assert Cargo.objects.latest("pk").importe_original == 15050


def test_la_coma_en_el_monto_de_una_transferencia_rechaza_igual(db):
    from transferencias.formularios import FormularioTransferencia

    datos = {"clave_rastreo": "ABC123XYZ", "monto": "1,50,00"}
    formulario = FormularioTransferencia(datos)
    assert not formulario.is_valid() and MENSAJE_COMA in formulario.errors["monto"]
    assert FormularioTransferencia({**datos, "monto": "150,50"}).is_valid()


def test_confirmar_la_contrasena_tras_un_envio_regresa_a_la_pagina_de_origen(db):
    roles = configurar("escuela")
    jefa = nuevo_usuario("jefa", roles["Supervisión"])
    web = cliente(jefa, reingreso=False)
    nuevo = Dispositivo.objects.create(hash_credencial="pNUEVO", codigo="NUEVO")
    ruta = reverse("dispositivo_aprobar", args=[nuevo.pk])
    pagina = reverse("dispositivos")
    primera = web.post(ruta, {"nombre": "Caja"}, HTTP_REFERER=f"http://testserver{pagina}")
    assert primera.status_code == 302 and primera.url == reverse("confirmar")
    final = web.post(reverse("confirmar"), {"contrasena": "Contrasena-de-prueba-2026"}, follow=True)
    assert final.status_code == 200 and final.redirect_chain[-1][0] == pagina
    assert "Contraseña confirmada. Vuelve a presionar el botón." in final.content.decode()
    nuevo.refresh_from_db()
    assert nuevo.estado == Dispositivo.PENDIENTE
    assert web.post(ruta, {"nombre": "Caja"}).status_code == 302
    nuevo.refresh_from_db()
    assert nuevo.estado == Dispositivo.APROBADO


@pytest.mark.parametrize("origen", ["//otro.sitio/x", "https://otro.sitio/x", ""])
def test_confirmar_nunca_regresa_a_una_direccion_externa(db, origen):
    roles = configurar("escuela")
    web = cliente(nuevo_usuario("jefa", roles["Supervisión"]), reingreso=False)
    nuevo = Dispositivo.objects.create(hash_credencial="pNUEVO", codigo="NUEVO")
    web.post(reverse("dispositivo_aprobar", args=[nuevo.pk]), {"nombre": "Caja"}, HTTP_REFERER=origen)
    respuesta = web.post(reverse("confirmar"), {"contrasena": "Contrasena-de-prueba-2026"})
    assert respuesta.status_code == 302 and respuesta.url == reverse("inicio")


def test_el_token_del_asistente_se_lee_del_archivo_en_cada_comprobacion(tmp_path, monkeypatch):
    from configuracion.asistente import _token_valido
    from configuracion.management.commands.inicializar import hashlib

    monkeypatch.setenv("COBRO_INSTANCIA", str(tmp_path))
    datos = {"token_asistente_hash": hashlib.sha256(b"viejo").hexdigest()}
    instancia.escribir(datos)
    assert _token_valido("viejo") and not _token_valido("nuevo")
    instancia.reemplazar({"token_asistente_hash": hashlib.sha256(b"nuevo").hexdigest()})
    assert _token_valido("nuevo") and not _token_valido("viejo")


def _rechazo(personas, ana, fondo):
    op, _ = _turno_con_piezas(personas, fondo)
    _, ficha, centavos = _cobrar(op, ana, "130", {20000: 1})
    malo = op.post(reverse("cobros:cobrar", args=[ana.pk]), {"paso": "confirmar", "ficha": ficha, "importe": centavos, "r_20000": 1, "c_5000": 1})
    assert malo.status_code == 200
    return malo.content.decode()


def test_tras_un_cambio_rechazado_solo_se_muestra_la_combinacion_del_programa(base):  # noqa: F811
    personas, ana = base
    pagina = _rechazo(personas, ana, {5000: 2, 2000: 5, 1000: 3})
    assert _propuesta(pagina) == {5000: 1, 2000: 1} and "70.00" in pagina


def test_tras_un_cambio_rechazado_sin_combinacion_solo_queda_el_importe(base):  # noqa: F811
    personas, ana = base
    pagina = _rechazo(personas, ana, {10000: 1})
    assert "con estas piezas" not in pagina and "Entrega exactamente estas piezas" not in pagina
    assert "captura las piezas que entregas" in pagina.casefold() and "70.00" in pagina


def _activar(activada):
    licencias.instalacion()
    Instalacion.objects.filter(pk=1).update(activada=activada)


TEXTOS = {
    "renovada": "Tu licencia está al día.",
    "sin_conexion": "No se pudo conectar. Revisa tu Internet e inténtalo otra vez.",
    "apagada": "Primero activa tu licencia con tu código.",
    "pago_pendiente": "Tu licencia no se pudo actualizar. Comunícate con quien te dio el programa.",
    "revocada": "Tu licencia no se pudo actualizar. Comunícate con quien te dio el programa.",
    "rechazada": "Tu licencia no se pudo actualizar. Comunícate con quien te dio el programa.",
}


@pytest.mark.parametrize("resultado", sorted(TEXTOS))
def test_renovar_muestra_el_texto_de_cada_resultado(db, monkeypatch, resultado):
    roles = configurar("escuela")
    web = cliente(nuevo_usuario("jefa", roles["Dirección"]))
    _activar(True)
    monkeypatch.setattr(licencias, "renovar", lambda: resultado)
    respuesta = web.post(reverse("licencias:renovar"), follow=True)
    assert respuesta.status_code == 200 and TEXTOS[resultado] in respuesta.content.decode()


def test_renovar_sin_activar_pide_el_codigo_y_exige_sesion_permiso_y_post(db, monkeypatch):
    roles = configurar("escuela")
    monkeypatch.setattr(licencias, "renovar", lambda: "renovada")
    web = cliente(nuevo_usuario("jefa", roles["Dirección"]))
    _activar(False)
    assert "Actualizar mi licencia ahora" not in web.get(reverse("licencias:estado")).content.decode()
    assert TEXTOS["apagada"] in web.post(reverse("licencias:renovar"), follow=True).content.decode()
    _activar(True)
    assert "Actualizar mi licencia ahora" in web.get(reverse("licencias:estado")).content.decode()
    assert web.get(reverse("licencias:renovar")).status_code == 405
    assert cliente().post(reverse("licencias:renovar")).status_code == 302
    sin_permiso = cliente(nuevo_usuario("otra", roles["Operación"]))
    assert sin_permiso.post(reverse("licencias:renovar")).status_code == 403


def test_el_instalador_pregunta_primero_si_conservar_y_borra_solo_tras_la_segunda():
    iss = (RAIZ / "instalacion" / "ariasmos.iss").read_text(encoding="utf-8-sig")
    cuerpo = iss[iss.index("procedure CurUninstallStepChanged"):]
    assert "¿Borrar también los datos?" not in iss
    primera, segunda = cuerpo.index("¿Conservar tus datos?"), cuerpo.index("¿Borrar todo?")
    asignacion = cuerpo.index("Accion := 'borrar'")
    assert primera < segunda < asignacion
    assert "MB_DEFBUTTON2" not in cuerpo[primera:segunda].split("¿Borrar todo?")[0].split("mbConfirmation")[1]


@pytest.mark.parametrize("nombre,esperado", [("Familia Pérez", "Familia Pérez"), ("Gómez", "Familia Gómez")])
def test_la_etiqueta_de_familia_no_se_repite(nombre, esperado):
    from configuracion.templatetags.formato import con_etiqueta

    assert con_etiqueta(nombre, "Familia") == esperado


JS_CAMPO = """
const fs = require("fs");
const manejadores = {};
global.window = {};
global.document = { addEventListener: (tipo, f) => { manejadores[tipo] = f; } };
eval(fs.readFileSync(process.argv[1], "utf8"));
const salida = JSON.parse(process.argv[2]).map(([tipo, texto]) => {
  const atributos = { "data-acepta": tipo };
  const campo = { value: texto, type: "text", selectionStart: null, matches: () => true, getAttribute: (n) => atributos[n] === undefined ? null : atributos[n], setSelectionRange() {} };
  manejadores.input({ target: campo });
  return campo.value;
});
console.log(JSON.stringify(salida));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_el_filtro_del_navegador_deja_pasar_la_coma_y_entiende_el_tope():
    entradas = [["porcentaje", "12,5"], ["porcentaje", "12，5"], ["porcentaje", "100,5"], ["porcentaje", "150"], ["dinero", "150，50"], ["dinero", "150٫50"], ["dinero", "150‚50"], ["dinero", "1,500.5"], ["dinero", "1.500,50"]]
    resultado = subprocess.run(["node", "-e", JS_CAMPO, str(RAIZ / "sistema" / "estaticos" / "js" / "captura.js"), json.dumps(entradas)], capture_output=True, text=True, check=True)
    assert json.loads(resultado.stdout) == ["12,5", "12,5", "100", "100", "150,50", "150,50", "150,50", "1,500.5", "1.500,50"]


def test_el_porcentaje_acepta_coma_decimal_en_el_servidor():
    from cobros.formularios import CampoPorcentaje

    assert CampoPorcentaje().clean("12,5") == 1250


@pytest.mark.parametrize("contenido", [None, "", "{roto", "[]", "{}", '{"token_asistente_hash": 5}', '{"token_asistente_hash": "ñ"}', '{"token_asistente_hash": "abc"}'])
def test_un_archivo_de_token_danado_no_deja_pasar_ningun_token(tmp_path, monkeypatch, settings, contenido):
    from configuracion.asistente import _token_valido

    monkeypatch.setenv("COBRO_INSTANCIA", str(tmp_path))
    if contenido is not None:
        (tmp_path / instancia.ARCHIVO).write_text(contenido, encoding="utf-8")
    assert not _token_valido(settings.TOKEN_ASISTENTE) and not _token_valido("ñ")


def test_el_asistente_deja_de_valer_si_cambia_el_token(db, tmp_path, monkeypatch):
    from django.test import Client

    from configuracion.asistente import _hash_del_token  # noqa: F401
    from nucleo import totp  # noqa: F401

    monkeypatch.setenv("COBRO_INSTANCIA", str(tmp_path))
    instancia.escribir({"token_asistente_hash": hashlib.sha256(b"viejo").hexdigest()})
    c = Client()
    datos = {"token": "viejo", "nombre": "Mi negocio", "plantilla": "generico", "zona_horaria": "America/Mexico_City"}
    assert c.post(reverse("asistente:inicio"), datos).url == reverse("asistente:marca")
    assert c.get(reverse("asistente:marca")).status_code == 200
    instancia.reemplazar({"token_asistente_hash": hashlib.sha256(b"nuevo").hexdigest()})
    assert c.get(reverse("asistente:marca")).status_code == 302


def test_renovar_regresa_a_la_pantalla_y_funciona_en_solo_consulta(db, monkeypatch):
    from licencias.middleware import LIBRES

    assert "licencias:renovar" in LIBRES
    roles = configurar("escuela")
    web = cliente(nuevo_usuario("jefa", roles["Dirección"]))
    _activar(True)
    monkeypatch.setattr(licencias, "renovar", lambda: "renovada")
    respuesta = web.post(reverse("licencias:renovar"))
    assert respuesta.status_code == 302 and respuesta.url == reverse("licencias:estado")
    plantilla = (RAIZ / "sistema" / "plantillas_html" / "licencias" / "estado.html").read_text(encoding="utf-8")
    assert "action=\"{% url 'licencias:estado' %}\"" in plantilla.split("_codigo.html")[0].rsplit("<form", 1)[1]


def test_renovar_tiene_freno_y_pasado_el_limite_no_llama_a_central(db, monkeypatch):
    roles = configurar("escuela")
    web = cliente(nuevo_usuario("jefa", roles["Dirección"]))
    _activar(True)
    llamadas = []
    monkeypatch.setattr(licencias, "renovar", lambda: llamadas.append(1) or "renovada")
    for _ in range(40):
        web.post(reverse("licencias:renovar"))
    assert 0 < len(llamadas) < 40
    assert "Demasiados intentos" in web.post(reverse("licencias:renovar"), follow=True).content.decode()
