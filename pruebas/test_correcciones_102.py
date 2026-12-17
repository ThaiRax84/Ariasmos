import hashlib
import os
import re
import sys
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from django.urls import reverse

from cobros.formularios import CampoImporte, CampoPorcentaje
from django import forms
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
function campo(tipo, previo, maximo) {
  const atributos = { "data-acepta": tipo, ...(tipo === "dinero" || tipo === "porcentaje" || tipo === "entero" ? { "data-maximo": String(maximo) } : { maxlength: String(maximo) }) };
  const c = { value: previo, type: "text", selectionStart: previo.length, selectionEnd: previo.length, matches: () => true, getAttribute: (n) => atributos[n] === undefined ? null : atributos[n],
    setRangeText(t, i, f) { c.value = c.value.slice(0, i) + t + c.value.slice(f); c.selectionStart = c.selectionEnd = i + t.length; } };
  return c;
}
function antes(c, inputType, data) {
  const e = { target: c, inputType, data, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  manejadores.beforeinput(e);
  return e.defaultPrevented;
}
function despues(c, inputType) { manejadores.input({ target: c, inputType }); }
const acciones = {
  tecla(c, texto) { if (!antes(c, "insertText", texto)) { c.value = c.value + texto; despues(c, "insertText"); } },
  pegar(c, texto) { manejadores.paste({ target: c, clipboardData: { getData: () => texto }, preventDefault() {} }); },
  soltar(c, texto) { if (!antes(c, "insertFromDrop", texto)) { c.value = c.value + texto; despues(c, "insertFromDrop"); } },
  componer(c, texto) { antes(c, "insertCompositionText", texto); c.value = texto; despues(c, "insertCompositionText"); },
  autocompletar(c, texto) { c.value = texto; despues(c, "insertReplacementText"); },
  borrar(c, texto) { antes(c, "deleteContentBackward"); c.value = texto; despues(c, "deleteContentBackward"); },
  arrastrar(c, texto) { const e = { target: c, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } }; manejadores.dragstart(e); c.value = e.defaultPrevented ? "cancelado" : "libre"; },
  codigo_y_soltar(c, texto) { c.value = "800.00"; acciones.soltar(c, texto); },
  codigo_y_autocompletar(c, texto) { c.value = "800.00"; acciones.autocompletar(c, texto); },
};
const salida = JSON.parse(process.argv[2]).map(([accion, tipo, previo, texto, maximo]) => {
  const c = campo(tipo, previo, maximo || 20);
  acciones[accion](c, texto);
  return c.value;
});
console.log(JSON.stringify(salida));
"""

CASOS_JS = [
    ["pegar", "dinero", "", "1.500", "1.500"], ["pegar", "dinero", "", "1.234", "1.234"], ["pegar", "dinero", "", "150、50", "150,50"],
    ["pegar", "dinero", "", "(150,50)", ""], ["pegar", "dinero", "7", "-5", "7"], ["pegar", "dinero", "", "$ 1,500.50 MXN", "1,500.50"],
    ["pegar", "dinero", "", "150\u202f,50", "150,50"], ["pegar", "dinero", "", "1.2.3", "1.2.3"], ["pegar", "dinero", "9", "1234567", "9", 6],
    ["pegar", "entero", "", "12.5", ""], ["pegar", "entero", "", "1,500", "1500"], ["pegar", "entero", "", "12,5", ""],
    ["pegar", "porcentaje", "", "12,5%", "12,5"], ["pegar", "porcentaje", "", "150", "150"], ["pegar", "porcentaje", "", "12;5", ""],
    ["tecla", "porcentaje", "10", "1", "10"], ["tecla", "porcentaje", "10", "0", "100"], ["tecla", "porcentaje", "12", ",", "12,"],
    ["tecla", "dinero", "1.50", "5", "1.50"], ["tecla", "dinero", "1.5", "0", "1.50"], ["tecla", "dinero", "1.5", ".", "1.5"],
    ["tecla", "dinero", "1.5", ",", "1.5,"], ["tecla", "dinero", "", "-", ""], ["tecla", "entero", "12", ".", "12"],
    ["soltar", "dinero", "7", "$150", "7"], ["soltar", "dinero", "", "$150", "150"], ["soltar", "dinero", "", "1234567", "", 6], ["soltar", "dinero", "12", "34", "1234"], ["soltar", "dinero", "7", "ab1", "7"], ["soltar", "dinero", "7", "ab1", "7"], ["soltar", "dinero", "7", "1.234", "71.234"],
    ["soltar", "entero", "7", "1.5", "7"], ["tecla", "hora", "12:3", "4", "12:34"], ["soltar", "hora", "", "12:3x", "12:3"],
    ["soltar", "usuario", "", "a b", "ab"], ["tecla", "porcentaje", "1,00", "0", "1,00"], ["tecla", "porcentaje", "12,", "5", "12,5"],
    ["pegar", "dinero", "7", "150 mil", "7"], ["pegar", "dinero", "7", "2 mil", "7"], ["pegar", "dinero", "7", "150 pza", "7"], ["pegar", "dinero", "7", "abc", "7"],
    ["pegar", "dinero", "7", "$", "7"], ["pegar", "dinero", "7", "MXN", "7"], ["pegar", "dinero", "", "50 MXN MXN", ""], ["pegar", "dinero", "", "$1,500.50 MXN", "1,500.50"],
    ["pegar", "dinero", "", "1500 mxn", "1500"], ["pegar", "dinero", "", "US$20", "20"],
    ["arrastrar", "dinero", "7", "", "cancelado"], ["arrastrar", "porcentaje", "7", "", "cancelado"], ["arrastrar", "entero", "7", "", "cancelado"], ["arrastrar", "usuario", "7", "", "libre"],
    ["autocompletar", "dinero", "7", "ab1", "ab1"], ["autocompletar", "dinero", "7", "$150", "150"], ["codigo_y_soltar", "dinero", "1500.00", "ab1", "800.00"],
    ["codigo_y_autocompletar", "dinero", "1500.00", "ab1", "ab1"], ["borrar", "dinero", "ab1", "ab", "ab"], ["borrar", "dinero", "a", "", ""],
    ["componer", "dinero", "7", "ab1", "ab1"], ["borrar", "dinero", "12", "$12", "12"],
]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_el_navegador_deja_entrar_la_cantidad_tal_cual_o_la_deja_como_estaba():
    entradas = [caso[:4] + caso[5:] for caso in CASOS_JS]
    resultado = subprocess.run(["node", "-e", JS_CAMPO, str(RAIZ / "sistema" / "estaticos" / "js" / "captura.js"), json.dumps(entradas)], capture_output=True, text=True, check=True)
    assert json.loads(resultado.stdout) == [caso[4] for caso in CASOS_JS]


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


@pytest.mark.parametrize("texto", ["100.01", "101", "12.345", "1.5.2", "-5", "abc"])
def test_el_porcentaje_del_servidor_rechaza_lo_que_no_cabe_con_mensaje(texto):
    from django import forms

    from cobros.formularios import CampoPorcentaje

    with pytest.raises(forms.ValidationError) as error:
        CampoPorcentaje().clean(texto)
    assert error.value.messages


@pytest.mark.parametrize("texto", ["12.5", "1.000", "12.0", "1,5", "abc"])
def test_el_entero_del_servidor_rechaza_lo_que_no_es_entero(texto):
    from django import forms

    with pytest.raises(forms.ValidationError):
        forms.IntegerField().clean(texto)
    assert forms.IntegerField().clean("12") == 12


def test_un_entero_con_punto_se_rechaza_desde_el_arranque():
    codigo = "import django; django.setup(); from django import forms\nf = forms.IntegerField()\n" "\ntry:\n f.clean('1.000'); print('ACEPTADO')\nexcept forms.ValidationError:\n print('RECHAZADO')"
    entorno = {**os.environ, "DJANGO_SETTINGS_MODULE": "proyecto.ajustes_pruebas", "PYTHONPATH": os.pathsep.join(str(RAIZ / c) for c in (".", "sistema"))}
    resultado = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, env=entorno, cwd=RAIZ, check=True)
    assert resultado.stdout.strip() == "RECHAZADO"


def test_las_monedas_del_navegador_son_las_del_servidor():
    from nucleo import dinero

    js = (RAIZ / "sistema" / "estaticos" / "js" / "captura.js").read_text(encoding="utf-8")
    inicial = re.search(r"var MONEDA_INICIAL = /\^\((.*?)\)\(\?=", js).group(1)
    final = re.search(r"var MONEDA_FINAL = /\(\?<=\[0-9\]\)\((.*?)\)\$/i", js).group(1)
    simbolos = [re.sub(r"\\(.)", r"\1", re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), parte)) for parte in inicial.split("|")]
    assert simbolos == list(dinero.SIMBOLOS)
    assert final.split("|") == list(dinero.CODIGOS)


def test_captura_js_no_guarda_valores_de_campos_entre_oyentes():
    js = (RAIZ / "sistema" / "estaticos" / "js" / "captura.js").read_text(encoding="utf-8")
    assert not re.search(r"WeakMap|\bMap\(|\bfoto\b|ultimo|defaultValue|focusin", js)
    assert len(re.findall(r"^  var ", js, re.M)) == len(re.findall(r"^  var [A-Z_]+ = ", js, re.M))


class _FormularioDeCantidades(forms.Form):
    importe = CampoImporte()
    porcentaje = CampoPorcentaje()
    entero = forms.IntegerField()
    usuario = forms.CharField(max_length=9)


def test_los_campos_de_cantidad_llevan_data_maximo_y_no_maxlength(db):
    formulario = _FormularioDeCantidades()
    assert 'data-maximo="16"' in str(formulario["importe"]) and "maxlength" not in str(formulario["importe"])
    assert 'data-maximo="6"' in str(formulario["porcentaje"]) and "maxlength" not in str(formulario["porcentaje"])
    assert "maxlength" not in str(formulario["entero"])
    assert 'maxlength="9"' in str(formulario["usuario"])
    panel = (RAIZ / "sistema" / "plantillas_html" / "cobros" / "_panel.html").read_text(encoding="utf-8")
    assert 'data-maximo="16" data-acepta="dinero"' in panel


def test_cuarenta_digitos_en_una_cantidad_se_rechazan_con_mensaje_sin_error(db):
    formulario = _FormularioDeCantidades({"importe": "1" * 40, "porcentaje": "1" * 40, "entero": "1" * 40, "usuario": "a"})
    assert not formulario.is_valid()
    assert set(formulario.errors) == {"importe", "porcentaje", "entero"} and all(formulario.errors.values())


@pytest.mark.parametrize("texto", ["9" * 40, "-" + "9" * 40])
def test_un_entero_de_cuarenta_digitos_se_rechaza_con_o_sin_signo(db, texto):
    from mensajes.formularios import FormularioPreparar

    with pytest.raises(forms.ValidationError) as error:
        forms.IntegerField().clean(texto)
    assert error.value.messages == ["Escribe un número más corto."]
    formulario = FormularioPreparar({"tipo": "recibo", "recibo": texto})
    assert not formulario.is_valid() and formulario.errors["recibo"]


def test_un_entero_normal_o_negativo_permitido_pasa_y_el_html_no_trae_max(db):
    assert forms.IntegerField().clean("12") == 12 and forms.IntegerField().clean("-12") == -12
    assert "max=" not in str(forms.IntegerField().widget.render("n", None))
    assert 'max="1000000000000"' not in str(_FormularioDeCantidades()["entero"])
