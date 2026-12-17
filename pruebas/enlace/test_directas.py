"""Pruebas directas del enlace: computadoras reales en procesos separados y Central simulada."""
import re

import pytest

from pruebas.enlace.procesos import Computadora, ErrorNodo
from pruebas.enlace.test_replica import Negocio, plantilla  # noqa: F401

CODIGO = re.compile(r"[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}")


@pytest.fixture
def negocio(plantilla, tmp_path):  # noqa: F811
    n = Negocio(plantilla, tmp_path / "negocio")
    yield n
    n.cerrar()


def _pagos(volcado):
    return len(volcado["filas"]["cobros_pago"])


def test_post_que_choca_se_reintenta_y_cobra_una_vez(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alcanzar")
    a("web", ruta="inicio")
    b("alta", nombre="Beto")
    conflictos = a("estado")["conflictos"]
    respuesta = a("post_cobro", nombre="Ana", importe=100)
    assert respuesta["estado"] == 302 and "/recibos/" in respuesta["url"]
    assert a("estado")["conflictos"] == conflictos + 1
    negocio.alcanzar_todos()
    assert _pagos(negocio.iguales()) == 1


def test_consulta_que_deja_bitacora_sin_central_da_503_y_deja_la_base_igual(negocio):
    a = negocio.equipos["a"]
    a("alta", nombre="Ana")
    a("cobro", nombre="Ana", importe=5000)
    a("web", ruta="inicio")
    antes = a("volcado")
    a("cortar_siempre", cortar=True)
    respuesta = a("recibo_pdf")
    assert respuesta["estado"] == 503 and "solo se puede consultar" in respuesta["cuerpo"]
    assert a("volcado") == antes
    a("cortar_siempre", cortar=False)
    assert a("resolver") == "entro"


def test_trabajador_sin_central_no_escribe_nada(negocio):
    a = negocio.equipos["a"]
    a("alta", nombre="Ana")
    antes = a("volcado")
    sin_conexion = a("ciclo")
    assert {texto for _, exito, texto in sin_conexion if exito} == {"omitida: sin conexión con Central"} and a("volcado") == antes
    a("marcar_conectado")
    a("cortar_siempre", cortar=True)
    cortado = a("ciclo")
    assert not any(exito for _, exito, texto in cortado if not texto.startswith("omitida")), cortado
    assert a("volcado") == antes


def test_transaccion_de_una_sentencia_con_returning(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    seq = a("estado")["seq"]
    clave = a("parametro", clave="prueba_returning")
    assert a("estado")["seq"] == seq + 1
    b("alcanzar")
    assert b("parametro", clave="otra_prueba") == clave + 1
    negocio.alcanzar_todos()
    assert any("'prueba_returning'" in fila for fila in negocio.iguales()["filas"]["configuracion_parametro"])


def test_la_ancla_de_auditoria_se_escribe_al_aplicar(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    a("cobro", nombre="Ana", importe=5000)
    b("alcanzar")
    ancla = b("ancla")
    assert ancla["autentica"] and ancla["ancla"] == ancla["ultimo"] == a("ancla")["ultimo"]


def test_puerta_de_version_deja_en_solo_consulta_sin_cambiar_la_base(negocio):
    a, b = negocio.equipos["a"], negocio.enlazar("b")
    a("alta", nombre="Ana")
    b("alcanzar")
    a("anuncio", version="99.0.0")
    b("alcanzar")
    antes = b("volcado")
    assert b("estado")["detenido"] == "version_vieja"
    with pytest.raises(ErrorNodo) as rechazo:
        b("cobro", nombre="Ana", importe=100)
    assert "Otra computadora ya usa la versión 99.0.0" in rechazo.value.respuesta["mensaje"]
    assert b("volcado") == antes


def test_pantallas_contra_el_motor_real(tmp_path, plantilla):  # noqa: F811
    central = str(tmp_path / "central.sqlite3")
    from pruebas.enlace.central_simulada import CentralSimulada

    CentralSimulada(central)
    negocio_hex = plantilla["negocio"].hex()
    a = Computadora(str(tmp_path / "a"), central, plantilla["semilla_a"], negocio_hex)
    b = Computadora(str(tmp_path / "b"), central, negocio=negocio_hex)
    try:
        a("sembrar")
        assert "Compartir los datos con otras computadoras" in a("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"]
        hoja = a("web", cliente="direccion", ruta="enlace:encender", metodo="post", datos={"nombre": "Caja Windows"})
        assert hoja["estado"] == 200 and "no-store" in hoja["cache"] and "Esta hoja solo se muestra ahora" in hoja["cuerpo"]
        inicio = a("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"]
        assert a("estado")["corta"] in inicio and "Caja Windows" in inicio
        codigo = CODIGO.search(a("web", cliente="direccion", ruta="enlace:codigo", metodo="post")["cuerpo"]).group(0)
        token = a("token")
        union = b("web", cliente="nuevo", ruta="enlace_unirse", metodo="post", datos={"token": token, "codigo": codigo.lower(), "nombre": "Caja Mac"})
        assert union["estado"] == 302, re.findall(r'class="[^"]*(?:error|aviso)[^"]*"[^>]*>([^<]+)', union["cuerpo"])
        aprobado = a("web", cliente="direccion", ruta="enlace:aprobar", metodo="post")
        assert aprobado["estado"] == 302
        assert "Caja Mac" in a("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"]
        assert b("web", cliente="nuevo", ruta="enlace_unirse", metodo="post", datos={"paso": "continuar"})["url"].endswith("/entrar/")
        b("web", cliente="direccion", ruta="enlace:inicio")
        a("alcanzar"), b("alcanzar")
        corta = a("estado")["corta"]
        assert corta == b("estado")["corta"]
        propias = [a("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"], b("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"]]
        assert all(corta in cuerpo and "Caja Mac" in cuerpo for cuerpo in propias)
        ajena = next(e["id_hex"] for e in a("resumen")["equipos"] if not e["propio"])
        assert "Caja Mac" in a("web", cliente="direccion", ruta="enlace:baja", args=[ajena])["cuerpo"]
        assert a("web", cliente="direccion", ruta="enlace:baja", args=[ajena], metodo="post")["estado"] == 302
        assert [e["nombre"] for e in a("resumen")["equipos"]] == ["Caja Windows"]
        with pytest.raises(ErrorNodo):
            b("alcanzar")
        assert b("resumen")["detenido"] == "fuera"
        assert "Dejó de compartir" in b("web", cliente="direccion", ruta="enlace:inicio")["cuerpo"]
    finally:
        a.cerrar()
        b.cerrar()
