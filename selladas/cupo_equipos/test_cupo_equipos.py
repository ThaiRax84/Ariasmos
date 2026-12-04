"""Ataques 1 a 8 y 10 del contrato 1.0.1 (cupo de computadoras), lado del programa."""
import ast
import base64
import io
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from cuentas import servicios as cuentas
from cuentas.models import Delegacion, Dispositivo
from licencias import reloj
from licencias import servicios as licencias
from nucleo import licencia
from nucleo.licencia import LicenciaInvalida, firmar
from pruebas.conftest import cliente

from .ayudas import (
    aprobados,
    aprobar_por_pantalla,
    carga_de,
    es_cupo,
    instalar,
    intentar_aprobar,
    licencia_con,
    llenar_hasta,
    mensaje,
    pendiente,
    sigue_pendiente,
)

RAIZ = Path(__file__).resolve().parents[2]


def tope():
    funcion = getattr(licencias, "equipos_permitidos", None)
    assert funcion is not None, "Falta licencias.servicios.equipos_permitidos del contrato"
    return funcion()


# 1. Tope lleno ---------------------------------------------------------------------------------


@pytest.mark.parametrize("n", [1, 2])
def test_1_tope_lleno_por_servicio(personas, central, n):
    instalar(central, ["inventario", f"equipos:{n}"])
    llenar_hasta(n)
    nuevo = pendiente()
    error = intentar_aprobar(nuevo, personas["dir"], "Caja extra")
    assert error is not None, f"Con equipos:{n} y {n} aprobadas se aprobó otra computadora"
    assert es_cupo(error), repr(error)
    assert str(error) == mensaje(n)
    assert sigue_pendiente(nuevo), "Rechazada por cupo, la computadora cambió de estado, nombre o quedó auditada como aprobada"
    assert aprobados() == n


def test_1_tope_lleno_por_la_pantalla(personas, central):
    instalar(central, ["equipos:2"])
    c = cliente(personas["dir"])  # su propia computadora ya cuenta como aprobada
    llenar_hasta(2)
    nuevo = pendiente()
    respuesta = aprobar_por_pantalla(c, nuevo)
    assert respuesta.status_code < 500
    assert sigue_pendiente(nuevo), "La pantalla aprobó una tercera computadora con equipos:2"
    assert mensaje(2) in respuesta.content.decode(), "La pantalla no muestra el mensaje exacto del cupo"
    assert aprobados() == 2


# 2. Hay lugar; quitar una libera el lugar ----------------------------------------------------


def test_2_hay_lugar_y_revocar_libera(personas, central):
    instalar(central, ["equipos:2"])
    llenar_hasta(1)
    segundo, tercero = pendiente(), pendiente()
    assert intentar_aprobar(segundo, personas["dir"]) is None, "Con 1 de 2 no se pudo aprobar"
    assert aprobados() == 2
    error = intentar_aprobar(tercero, personas["dir"])
    assert error is not None and es_cupo(error), "Con 2 de 2 se aprobó una tercera"
    assert sigue_pendiente(tercero)
    cuentas.revocar_dispositivo(Dispositivo.objects.get(pk=segundo.pk), personas["dir"])
    assert intentar_aprobar(Dispositivo.objects.get(pk=tercero.pk), personas["dir"]) is None, "Quitar una no liberó el lugar"
    assert aprobados() == 2


# 3. Ya pasado del tope ---------------------------------------------------------------------------


def test_3_pasado_del_tope_no_expulsa_pero_no_aprueba_otra(personas, central):
    cliente(personas["dir"])
    llenar_hasta(3)
    instalar(central, ["equipos:2"])
    assert aprobados() == 3, "Una licencia con tope menor expulsó computadoras ya aprobadas"
    viejos = list(Dispositivo.objects.filter(estado=Dispositivo.APROBADO))
    nuevo = pendiente()
    error = intentar_aprobar(nuevo, personas["dir"])
    assert error is not None and es_cupo(error), "Con 3 aprobadas y equipos:2 se aprobó una cuarta"
    assert str(error) == mensaje(2)
    cuentas.revocar_dispositivo(viejos[0], personas["dir"])
    error = intentar_aprobar(Dispositivo.objects.get(pk=nuevo.pk), personas["dir"])
    assert error is not None and es_cupo(error), "Con 2 aprobadas y equipos:2 se aprobó una tercera"
    cuentas.revocar_dispositivo(viejos[1], personas["dir"])
    assert intentar_aprobar(Dispositivo.objects.get(pk=nuevo.pk), personas["dir"]) is None, "Con 1 de 2 no se pudo aprobar"
    assert aprobados() == 2


def test_3_las_aprobadas_siguen_entrando(personas, central):
    c = cliente(personas["dir"])
    llenar_hasta(3)
    instalar(central, ["equipos:2"])
    respuesta = c.get("/cuentas/dispositivos/")
    assert respuesta.status_code == 200, "Una computadora ya aprobada dejó de entrar al bajar el tope"


# 4. Sin tope (controles: pasan hoy y deben seguir pasando) --------------------------------------


def _preparar(estado, encender):
    if estado == "libre":
        assert licencias.situacion().estado == "libre"
        return
    privada = encender()
    if estado == "por_activar":
        assert licencias.situacion().estado == "por_activar"
        return
    instalar(privada, ["inventario", "otro:3"])


@pytest.mark.parametrize("estado", ["libre", "licencia_sin_equipos"])
def test_4_sin_tope_se_aprueba_sin_limite(personas, encender, estado):
    _preparar(estado, encender)
    llenar_hasta(6)
    nuevos = [pendiente() for _ in range(3)]
    for nuevo in nuevos:
        assert intentar_aprobar(nuevo, personas["dir"]) is None, f"En {estado} hubo tope"
    assert aprobados() == 9


@pytest.mark.parametrize("estado", ["libre", "por_activar", "licencia_sin_equipos"])
def test_4_sin_tope_equipos_permitidos_es_none(personas, encender, estado):
    _preparar(estado, encender)
    assert tope() is None


SIN_ACTIVAR = "Activa tu licencia para conectar más computadoras."
SIN_VIGENCIA = "Tu licencia no está vigente. Reactívala para conectar más computadoras."


def test_4_sin_activar_solo_entra_la_primera_y_las_ya_aprobadas_se_quedan(personas, encender):
    from cuentas.models import Dispositivo

    encender()
    assert licencias.situacion().estado == "por_activar"
    llenar_hasta(3)
    error = intentar_aprobar(pendiente(), personas["dir"])
    assert es_cupo(error) and str(error) == SIN_ACTIVAR
    assert aprobados() == 3, "Las ya aprobadas se quedan; no entra otra"
    Dispositivo.objects.all().delete()
    assert intentar_aprobar(pendiente(), personas["dir"]) is None, "La primera computadora siempre entra"
    assert es_cupo(intentar_aprobar(pendiente(), personas["dir"])) and aprobados() == 1


def test_4_licencia_sin_vigencia_solo_entra_la_primera(personas, central, monkeypatch):
    from cuentas.models import Dispositivo

    instalar(central, ["equipos:5"], dias=1)
    base = reloj.ahora()
    monkeypatch.setattr(reloj, "ahora", lambda: base + timedelta(days=30))
    assert licencias.situacion().estado == "solo_consulta"
    llenar_hasta(2)
    error = intentar_aprobar(pendiente(), personas["dir"])
    assert es_cupo(error) and str(error) == SIN_VIGENCIA
    assert aprobados() == 2
    Dispositivo.objects.all().delete()
    assert intentar_aprobar(pendiente(), personas["dir"]) is None, "Sin ninguna aprobada, la primera entra para poder reactivar"
    assert aprobados() == 1


def test_4_tope_en_vigente_y_gracia_pero_no_en_solo_consulta(personas, central, monkeypatch):
    instalar(central, ["equipos:2"], dias=1)
    assert tope() == 2
    base = reloj.ahora()
    monkeypatch.setattr(reloj, "ahora", lambda: base + timedelta(days=3))
    assert licencias.situacion().estado == "gracia"
    assert tope() == 2
    monkeypatch.setattr(reloj, "ahora", lambda: base + timedelta(days=30))
    assert licencias.situacion().estado == "solo_consulta"
    assert tope() is None


# 5. Texto raro en la licencia --------------------------------------------------------------------

RAROS = [
    ["equipos:0"],
    ["equipos:-1"],
    ["equipos:+3"],
    ["equipos:abc"],
    ["equipos: 3"],
    ["equipos:3 "],
    ["equipos:3\n"],
    ["equipos:1_0"],
    ["equipos:100"],
    ["equipos:"],
    ["EQUIPOS:2"],
    ["Equipos:2"],
    [" equipos:2"],
    ["equipos:2.0"],
    [2],
    [None],
    [["equipos:2"]],
    [{"equipos": 2}],
    [],
    "equipos:2",
    ("equipos:2",),
    None,
    {"equipos:2": 1},
]


def equipos_de():
    funcion = getattr(licencia, "equipos_de", None)
    assert funcion is not None, "Falta nucleo.licencia.equipos_de del contrato"
    return funcion


@pytest.mark.parametrize("modulos", RAROS, ids=repr)
def test_5_texto_raro_se_ignora(modulos):
    assert equipos_de()(modulos) is None


@pytest.mark.parametrize(
    "modulos,esperado",
    [
        (["equipos:2", "equipos:9"], 2),
        (["equipos:9", "equipos:2"], 2),
        (["equipos:1"], 1),
        (["equipos:99"], 99),
        ([5, None, "equipos:abc", "EQUIPOS:1", "equipos:0", "equipos:4", "inventario"], 4),
        (["equipos:100", "equipos:3"], 3),
    ],
    ids=repr,
)
def test_5_el_menor_valido(modulos, esperado):
    assert equipos_de()(modulos) == esperado


def test_5_prefijo_y_modulo():
    assert getattr(licencia, "PREFIJO_EQUIPOS", None) == "equipos:"
    assert licencia.modulo_de_equipos(4) == "equipos:4"


def test_5_licencia_con_textos_raros_no_pone_tope(personas, central):
    instalar(central, ["equipos:0", "EQUIPOS:1", "equipos: 1", "equipos:-1", "equipos:abc", "equipos:100"])
    assert tope() is None
    llenar_hasta(4)
    assert intentar_aprobar(pendiente(), personas["dir"]) is None


def test_5_dos_topes_vale_el_menor(personas, central):
    instalar(central, ["equipos:9", "equipos:2"])
    assert tope() == 2
    llenar_hasta(2)
    error = intentar_aprobar(pendiente(), personas["dir"])
    assert error is not None and es_cupo(error), "Con equipos:9 y equipos:2 se aprobó una tercera"


# 6. Licencia alterada ----------------------------------------------------------------------------


def test_6_licencia_alterada_se_rechaza_y_el_tope_sigue(personas, central):
    buena = instalar(central, ["equipos:2"])
    carga = base64.b64decode(buena["carga"])
    assert b'"equipos:2"' in carga
    alterada = {"carga": base64.b64encode(carga.replace(b'"equipos:2"', b'"equipos:99"')).decode(), "firma": buena["firma"]}
    with pytest.raises(LicenciaInvalida) as error:
        licencias.instalar(alterada)
    assert error.value.motivo == "firma"
    # Otra llave (no la de Central) tampoco sirve.
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    ajena = firmar({**carga_de(licencia_con(central, ["equipos:99"])), "emitida": carga_de(buena)["emitida"]}, Ed25519PrivateKey.generate())
    with pytest.raises(LicenciaInvalida):
        licencias.instalar(ajena)
    assert tope() == 2
    llenar_hasta(2)
    resultado = intentar_aprobar(pendiente(), personas["dir"])
    assert resultado is not None and es_cupo(resultado), "Tras intentar alterar la licencia se aprobó una tercera con equipos:2"


# 7. Dos a la vez ---------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_7_dos_aprobaciones_a_la_vez_con_un_lugar(personas, central):
    instalar(central, ["equipos:2"])
    llenar_hasta(1)
    uno, otro = pendiente(), pendiente()
    barrera = threading.Barrier(2)
    resultados, errores = [], []

    def aprobar(dispositivo):
        try:
            barrera.wait()
            resultados.append(intentar_aprobar(Dispositivo.objects.get(pk=dispositivo.pk), personas["dir"]))
        except Exception as error:
            errores.append(error)
        finally:
            connection.close()

    hilos = [threading.Thread(target=aprobar, args=(d,)) for d in (uno, otro)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert not errores, errores
    assert aprobados() == 2, f"Con un lugar libre, dos aprobaciones simultáneas dejaron {aprobados()} aprobadas"
    pasaron = [r for r in resultados if r is None]
    rechazos = [r for r in resultados if r is not None]
    assert len(pasaron) == 1 and len(rechazos) == 1
    assert es_cupo(rechazos[0]), repr(rechazos[0])


# 8. Todos los caminos ------------------------------------------------------------------------------


def test_8_delegacion_no_salta_el_tope(personas, central):
    instalar(central, ["equipos:2"])
    receptor = personas["op"]
    assert not receptor.tiene_permiso_de_rol("aprobar_dispositivos"), "La prueba necesita un rol sin el permiso"
    Delegacion.objects.create(otorgante=personas["dir"], receptor=receptor, permiso="aprobar_dispositivos", vence=timezone.now() + timedelta(days=1), motivo="prueba")
    c = cliente(receptor)
    llenar_hasta(2)
    nuevo = pendiente()
    respuesta = aprobar_por_pantalla(c, nuevo)
    assert respuesta.status_code < 500
    assert sigue_pendiente(nuevo), "Con una delegación se aprobó una tercera con equipos:2"
    assert aprobados() == 2


def test_8_comando_de_consola_no_salta_el_tope(personas, central):
    instalar(central, ["equipos:2"])
    llenar_hasta(2)
    nuevo = pendiente("CUPO77")
    try:
        call_command("aprobar_dispositivo", "CUPO77", stdout=io.StringIO(), stderr=io.StringIO())
    except Exception:
        pass  # el contrato no fija cómo avisa la consola; importa que no apruebe
    assert sigue_pendiente(nuevo), "El comando aprobar_dispositivo aprobó una tercera con equipos:2"
    assert aprobados() == 2


def test_8_asistente_con_tope_1_aprueba_la_primera_y_no_la_segunda(db, central):
    from selladas.asistente.test_enter_y_autenticador import PASOS, configurado_por, destino, enviar
    from django.test import Client

    instalar(central, ["equipos:1"])
    c = Client()
    respuesta = None
    for paso in PASOS:
        respuesta = enviar(c, paso)
    assert destino(respuesta).endswith("/") and configurado_por("jefa")
    assert aprobados() == 1, "El asistente no aprobó la computadora principal con equipos:1"
    nuevo = pendiente()
    respuesta = aprobar_por_pantalla(c, nuevo)
    assert respuesta.status_code < 500
    assert sigue_pendiente(nuevo), "Tras el asistente con equipos:1 se aprobó una segunda computadora"
    assert mensaje(1) in respuesta.content.decode()


def _asigna_aprobado(nodo):
    def es_aprobado(valor):
        return (isinstance(valor, ast.Attribute) and valor.attr == "APROBADO") or (isinstance(valor, ast.Constant) and valor.value == "aprobado")

    if isinstance(nodo, (ast.Assign, ast.AnnAssign)):
        objetivos = nodo.targets if isinstance(nodo, ast.Assign) else [nodo.target]
        return es_aprobado(nodo.value) and any(isinstance(t, ast.Attribute) and t.attr == "estado" for t in objetivos)
    if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr in ("update", "create", "get_or_create", "update_or_create", "bulk_update"):
        return any(k.arg == "estado" and es_aprobado(k.value) for k in nodo.keywords) or any(
            isinstance(k.value, ast.Dict) and any(isinstance(c, ast.Constant) and c.value == "estado" and es_aprobado(v) for c, v in zip(k.value.keys, k.value.values)) for k in nodo.keywords
        )
    return False


def test_8_solo_aprobar_dispositivo_pone_aprobado():
    lugares = []
    for archivo in sorted((RAIZ / "sistema").rglob("*.py")):
        if "migrations" in archivo.parts:
            continue
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        for funcion in [n for n in ast.walk(arbol) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [arbol]:
            cuerpo = funcion.body if funcion is not arbol else [n for n in arbol.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
            for sentencia in cuerpo:
                for nodo in ast.walk(sentencia):
                    if _asigna_aprobado(nodo):
                        nombre = getattr(funcion, "name", "<módulo>")
                        lugares.append((archivo.relative_to(RAIZ).as_posix(), nombre))
    unicos = sorted(set(lugares))
    assert ("sistema/cuentas/servicios.py", "aprobar_dispositivo") in unicos
    assert all(lugar == ("sistema/cuentas/servicios.py", "aprobar_dispositivo") for lugar in unicos), unicos


# 10. Programas viejos (controles) ----------------------------------------------------------------


def test_10_campos_y_formato_no_cambian():
    assert licencia.FORMATO == 1
    assert licencia.CAMPOS["licencia"] == ("formato", "producto", "tipo", "negocio", "instalacion", "plan", "modulos", "serie", "emitida", "vence", "dias_gracia")


def test_10_licencia_con_equipos_pasa_abrir(db, central):
    from selladas.licencia_autenticador.ayudas import crudos

    documento = licencia_con(central, ["equipos:3"])
    carga = licencia.abrir(documento, [crudos(central)], "licencia")
    assert carga["modulos"] == ["equipos:3"]
